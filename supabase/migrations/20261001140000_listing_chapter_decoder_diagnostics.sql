BEGIN;
SET LOCAL lock_timeout='5s';
CREATE TABLE public.listing_chapter_operator_runs (
 id uuid PRIMARY KEY, purpose text NOT NULL, provider text NOT NULL CHECK(provider='modal'),
 reserved_usd numeric(12,4) NOT NULL CHECK(reserved_usd>0), actual_usd numeric(12,4) CHECK(actual_usd>=0),
 created_at timestamptz NOT NULL DEFAULT now(), finished_at timestamptz, reconciled_at timestamptz,
 execution jsonb, evidence jsonb NOT NULL DEFAULT '{}'
);
ALTER TABLE public.listing_chapter_operator_runs ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.listing_chapter_operator_runs FROM PUBLIC,anon,authenticated;
GRANT ALL ON public.listing_chapter_operator_runs TO service_role;
ALTER TABLE public.listing_chapter_attempts ADD COLUMN engine_hash text CHECK(engine_hash ~ '^[a-f0-9]{64}$');
CREATE FUNCTION public.validate_listing_chapter_decoder_diagnostic(d jsonb) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path='' AS $$
DECLARE k text;
BEGIN
 IF jsonb_typeof(d)<>'object' OR octet_length(d::text)>4096 THEN RETURN false; END IF;
 IF NOT d ?& ARRAY['version','stage','code','tool','toolVersion','commandRecipe','exitCode','signal','elapsedMs','stderrTail','truncated'] THEN RETURN false; END IF;
 FOR k IN SELECT jsonb_object_keys(d) LOOP
  IF k<>ALL(ARRAY['version','stage','code','tool','toolVersion','commandRecipe','exitCode','signal','elapsedMs','stderrTail','truncated']) THEN RETURN false; END IF;
 END LOOP;
 FOREACH k IN ARRAY ARRAY['stage','code','tool','toolVersion','commandRecipe','stderrTail'] LOOP
  IF jsonb_typeof(d->k)<>'string' THEN RETURN false; END IF;
 END LOOP;
 IF d->'version'<>'1'::jsonb OR d->>'stage' NOT IN ('probe','coarse_frames','refinement_frames')
  OR d->>'tool' NOT IN ('ffmpeg','ffprobe') OR d->>'commandRecipe'<>'chapter-decode-v1'
  OR jsonb_typeof(d->'code')<>'string' OR (d->>'code')!~'^[a-z_]{1,100}$'
  OR jsonb_typeof(d->'toolVersion')<>'string' OR length(d->>'toolVersion')>160
  OR jsonb_typeof(d->'stderrTail')<>'string' OR octet_length(d->>'stderrTail')>2048
  OR jsonb_typeof(d->'truncated')<>'boolean'
  OR jsonb_typeof(d->'elapsedMs')<>'number' OR (d->>'elapsedMs')!~'^[0-9]+$' THEN RETURN false; END IF;
 FOREACH k IN ARRAY ARRAY['exitCode','signal'] LOOP
  IF d->k<>'null'::jsonb AND (jsonb_typeof(d->k)<>'number' OR (d->>k)!~'^-?[0-9]+$') THEN RETURN false; END IF;
 END LOOP;
 IF d->'signal'<>'null'::jsonb AND (d->>'signal')::numeric NOT BETWEEN 1 AND 128 THEN RETURN false; END IF;
 RETURN true;
END $$;
REVOKE ALL ON FUNCTION public.validate_listing_chapter_decoder_diagnostic(jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.validate_listing_chapter_decoder_diagnostic(jsonb) TO service_role;
CREATE FUNCTION public.retry_listing_chapter_job(p_job uuid,p_engine_hash text) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE j public.listing_chapter_jobs; p public.listing_chapter_policies;
BEGIN
 SELECT * INTO j FROM public.listing_chapter_jobs WHERE id=p_job FOR UPDATE;
 IF NOT FOUND OR j.state<>'failed' OR j.attempts>=3 THEN RAISE EXCEPTION 'chapter_retry_not_eligible' USING ERRCODE='55000'; END IF;
 SELECT * INTO p FROM public.listing_chapter_policies WHERE config_hash=j.config_hash FOR SHARE;
 IF NOT p.admission_enabled OR p.engine_hash IS DISTINCT FROM p_engine_hash
  OR NOT (p.admit_all_revisions OR j.output_revision_id=ANY(p.admitted_revision_ids))
  OR EXISTS(SELECT 1 FROM public.listing_chapter_attempts WHERE job_id=j.id AND finished_at IS NULL)
  OR NOT EXISTS(SELECT 1 FROM public.listing_video_assets a JOIN public.listing_video_output_revisions r ON r.id=j.output_revision_id
    JOIN public.listings l ON l.id=j.listing_id JOIN public.listing_video_variants v ON v.id=j.variant_id
    WHERE a.id=j.asset_id AND r.asset_id=a.id AND r.state='ready' AND l.media_retired_at IS NULL
      AND (a.playable_output_revision_id=r.id OR a.lifecycle_state='candidate') AND a.lifecycle_state IN ('current','candidate')
      AND v.asset_id=a.id AND v.output_revision_id=r.id AND v.checksum_sha256=j.checksum AND v.verified_at IS NOT NULL AND v.timeline_compatible)
 THEN RAISE EXCEPTION 'chapter_retry_identity_changed' USING ERRCODE='55000'; END IF;
 UPDATE public.listing_chapter_jobs SET state='queued',next_at=now(),failure_code=NULL WHERE id=j.id;
 RETURN j.id;
END $$;
REVOKE ALL ON FUNCTION public.retry_listing_chapter_job(uuid,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.retry_listing_chapter_job(uuid,text) TO service_role;
CREATE OR REPLACE FUNCTION public.listing_chapter_control(p_action text,p_payload jsonb) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE a public.listing_chapter_attempts; j public.listing_chapter_jobs; b public.listing_chapter_budget;
 v public.listing_video_variants; r public.listing_video_output_revisions; p public.listing_chapter_policies;
 output jsonb; candidates jsonb; new_id uuid; h public.listing_chapter_heads;
BEGIN
 IF p_action='metrics' THEN
   RETURN jsonb_build_object(
     'scopeEnforced',true,
     'admissionPolicies',(SELECT count(*) FROM public.listing_chapter_policies WHERE admission_enabled),
     'broadAdmissionPolicies',(SELECT count(*) FROM public.listing_chapter_policies WHERE admission_enabled AND admit_all_revisions),
     'automaticPublicationPolicies',(SELECT count(*) FROM public.listing_chapter_policies WHERE auto_publish),
     'scopedRevisions',(SELECT COALESCE(sum(cardinality(admitted_revision_ids)),0) FROM public.listing_chapter_policies WHERE admission_enabled),
     'queued',(SELECT count(*) FROM public.listing_chapter_jobs WHERE state='queued'),
     'oldestQueueSeconds',COALESCE((SELECT extract(epoch FROM now()-min(created_at)) FROM public.listing_chapter_jobs WHERE state='queued'),0),
     'active',(SELECT count(*) FROM public.listing_chapter_attempts WHERE finished_at IS NULL),
     'unresolvedExecutions',(SELECT count(*) FROM public.listing_chapter_attempts WHERE execution IS NULL AND cleanup_at IS NULL AND created_at<now()-interval '10 minutes'),
     'cleanupBacklog',(SELECT count(*) FROM public.listing_chapter_attempts WHERE finished_at IS NOT NULL AND cleanup_at IS NULL),
     'failed',(SELECT count(*) FROM public.listing_chapter_jobs WHERE state='failed'),
     'completed',(SELECT count(*) FROM public.listing_chapter_jobs WHERE state='ready'),
     'budget',(SELECT to_jsonb(budget) FROM public.listing_chapter_budget budget WHERE id));
 END IF;
 IF p_action='promote' THEN RETURN jsonb_build_object('promoted',public.promote_listing_chapters(p_payload->>'configHash')); END IF;
 IF p_action='claim' THEN
   -- Pause this provider after five recent failures; other providers are never
   -- selected automatically. New attempts resume after the rolling window.
   IF (SELECT count(*) FROM public.listing_chapter_diagnostics diagnostic
       JOIN public.listing_chapter_attempts attempt ON attempt.id=diagnostic.attempt_id
       WHERE attempt.provider=p_payload->>'provider' AND attempt.finished_at>now()-interval '15 minutes'
         AND diagnostic.metadata ? 'code')>=5 THEN RETURN NULL; END IF;
   SELECT * INTO b FROM public.listing_chapter_budget WHERE id FOR UPDATE;
   IF b.spent_usd+b.reserved_usd+b.attempt_reservation_usd>b.limit_usd OR
      (SELECT count(*) FROM public.listing_chapter_attempts WHERE finished_at IS NULL)>=b.concurrency_limit THEN RETURN NULL; END IF;
   SELECT q.* INTO j FROM public.listing_chapter_jobs q JOIN public.listing_chapter_policies policy ON policy.config_hash=q.config_hash
     JOIN public.listing_video_output_revisions revision_row ON revision_row.id=q.output_revision_id
     JOIN public.listing_video_assets x ON x.id=q.asset_id
     WHERE q.state='queued' AND q.next_at<=now() AND q.attempts<3 AND policy.admission_enabled AND revision_row.state='ready'
     AND x.lifecycle_state IN ('current','candidate')
     AND (x.playable_output_revision_id=q.output_revision_id OR x.lifecycle_state='candidate')
     AND (policy.admit_all_revisions OR q.output_revision_id=ANY(policy.admitted_revision_ids))
     ORDER BY q.created_at FOR UPDATE OF q SKIP LOCKED LIMIT 1;
   IF NOT FOUND THEN RETURN NULL; END IF;
   INSERT INTO public.listing_chapter_attempts(job_id,provider,reserved_usd,engine_hash)
     VALUES(j.id,p_payload->>'provider',b.attempt_reservation_usd,(SELECT engine_hash FROM public.listing_chapter_policies WHERE config_hash=j.config_hash)) RETURNING * INTO a;
   UPDATE public.listing_chapter_budget SET reserved_usd=reserved_usd+b.attempt_reservation_usd WHERE id;
   UPDATE public.listing_chapter_jobs SET state='dispatching',attempts=attempts+1 WHERE id=j.id;
   RETURN jsonb_build_object('attemptId',a.id,'leaseToken',a.lease_token,'configHash',j.config_hash,'engineVersion','0.2.0','engineHash',(SELECT engine_hash FROM public.listing_chapter_policies WHERE config_hash=j.config_hash));
 END IF;
 IF p_action='backfill' THEN
   FOR r IN SELECT x.* FROM public.listing_video_output_revisions x
     JOIN public.listing_video_assets asset ON asset.id=x.asset_id
     JOIN public.listings listing ON listing.id=asset.listing_id
     WHERE listing.media_retired_at IS NULL
       AND (NOT p_payload ? 'listingIds' OR asset.listing_id IN (SELECT value::uuid FROM jsonb_array_elements_text(p_payload->'listingIds')))
       AND x.state='ready' AND asset.lifecycle_state IN ('current','candidate')
       AND EXISTS(SELECT 1 FROM public.listing_chapter_policies policy WHERE policy.admission_enabled
         AND (policy.admit_all_revisions OR x.id=ANY(policy.admitted_revision_ids))
         AND NOT EXISTS(SELECT 1 FROM public.listing_chapter_jobs existing
           WHERE existing.output_revision_id=x.id AND existing.config_hash=policy.config_hash))
     ORDER BY x.id LIMIT 100 LOOP
     PERFORM public.enqueue_listing_chapters(r.id);
   END LOOP;
   RETURN '{}'::jsonb;
 END IF;
 IF p_action='reconcile' THEN
   PERFORM public.listing_chapter_control('backfill','{}'::jsonb);
   PERFORM public.promote_listing_chapters(NULL);
   DELETE FROM public.listing_chapter_diagnostics diagnostic USING public.listing_chapter_attempts attempt,public.listing_chapter_jobs job
     WHERE diagnostic.expires_at<now() AND attempt.id=diagnostic.attempt_id AND job.id=attempt.job_id
       AND NOT public.listing_video_has_retention_hold(job.listing_id,job.asset_id,job.output_revision_id);
   UPDATE public.listing_chapter_jobs q SET state='cancelled',failure_code='media_superseded'
     WHERE q.state IN ('queued','dispatching','processing') AND NOT EXISTS(
       SELECT 1 FROM public.listing_video_assets asset JOIN public.listing_video_output_revisions rev ON rev.asset_id=asset.id
       WHERE asset.id=q.asset_id AND rev.id=q.output_revision_id AND rev.state='ready'
         AND asset.lifecycle_state IN ('current','candidate')
         AND (asset.playable_output_revision_id=q.output_revision_id OR asset.lifecycle_state='candidate'));
   UPDATE public.listing_chapter_attempts attempt SET finished_at=now()
     WHERE attempt.finished_at IS NULL AND EXISTS(SELECT 1 FROM public.listing_chapter_jobs job
       WHERE job.id=attempt.job_id AND job.state='cancelled');
   -- Results are retained; image-free diagnostics expire separately. Reservations
   -- remain charged until actual provider billing is reconciled by an operator.
   FOR a IN SELECT * FROM public.listing_chapter_attempts WHERE finished_at IS NULL AND lease_until<now() FOR UPDATE SKIP LOCKED LOOP
     INSERT INTO public.listing_chapter_diagnostics(attempt_id,metadata) VALUES(a.id,'{"code":"lease_expired"}') ON CONFLICT DO NOTHING;
     UPDATE public.listing_chapter_attempts SET finished_at=now() WHERE id=a.id;
     UPDATE public.listing_chapter_jobs SET state=CASE WHEN attempts<3 THEN 'queued' ELSE 'failed' END,
       next_at=now()+CASE WHEN attempts=1 THEN interval '1 minute' ELSE interval '5 minutes' END,
       failure_code='lease_expired' WHERE id=a.job_id;
   END LOOP;
   RETURN COALESCE((SELECT jsonb_agg(jsonb_build_object('attemptId',id,'provider',provider,'execution',execution,'createdAt',created_at,'finished',finished_at IS NOT NULL))
     FROM public.listing_chapter_attempts WHERE cleanup_at IS NULL AND (finished_at IS NOT NULL OR execution IS NULL)),'[]'::jsonb);
 END IF;
 IF p_action='bill' THEN PERFORM 1 FROM public.listing_chapter_budget WHERE id FOR UPDATE; END IF;
 SELECT * INTO a FROM public.listing_chapter_attempts WHERE id=(p_payload->>'attemptId')::uuid FOR UPDATE;
 IF NOT FOUND THEN RAISE EXCEPTION 'chapter_attempt_invalid' USING ERRCODE='42501'; END IF;
 IF p_action='dispatched' THEN
   UPDATE public.listing_chapter_attempts SET execution=p_payload->'execution' WHERE id=a.id AND execution IS NULL;
   RETURN '{}'::jsonb;
 ELSIF p_action='cleaned' THEN
   UPDATE public.listing_chapter_attempts SET cleanup_at=now() WHERE id=a.id AND finished_at IS NOT NULL; RETURN '{}'::jsonb;
 ELSIF p_action='bill' THEN
   IF a.finished_at IS NULL THEN RAISE EXCEPTION 'chapter_attempt_not_finished' USING ERRCODE='55000'; END IF;
   IF a.reconciled_at IS NULL THEN
     IF (p_payload->>'actualUsd')::numeric<0 THEN RAISE EXCEPTION 'chapter_cost_invalid'; END IF;
     UPDATE public.listing_chapter_budget SET reserved_usd=reserved_usd-a.reserved_usd,
       spent_usd=spent_usd+(p_payload->>'actualUsd')::numeric WHERE id;
     UPDATE public.listing_chapter_attempts SET actual_usd=(p_payload->>'actualUsd')::numeric,reconciled_at=now() WHERE id=a.id;
   END IF; RETURN '{}'::jsonb;
 END IF;
 IF a.lease_token::text IS DISTINCT FROM p_payload->>'leaseToken' OR a.lease_until<now()
    THEN RAISE EXCEPTION 'chapter_lease_lost' USING ERRCODE='42501'; END IF;
 SELECT * INTO j FROM public.listing_chapter_jobs WHERE id=a.job_id FOR UPDATE;
 IF a.finished_at IS NOT NULL THEN
   IF p_action='complete' AND j.state='ready' THEN RETURN '{"completed":true}'::jsonb; END IF;
   RETURN NULL;
 END IF;
 SELECT * INTO r FROM public.listing_video_output_revisions WHERE id=j.output_revision_id;
 IF r.state<>'ready' OR NOT EXISTS(SELECT 1 FROM public.listing_video_assets WHERE id=j.asset_id AND lifecycle_state IN ('current','candidate')) THEN
   UPDATE public.listing_chapter_attempts SET finished_at=now() WHERE id=a.id;
   UPDATE public.listing_chapter_jobs SET state='cancelled' WHERE id=j.id;
   RETURN NULL;
 END IF;
 SELECT * INTO v FROM public.listing_video_variants WHERE id=j.variant_id;
 SELECT * INTO p FROM public.listing_chapter_policies WHERE config_hash=j.config_hash;
 IF p_action='diagnostics' THEN
   IF jsonb_typeof(p_payload->'metadata') IS DISTINCT FROM 'object' OR octet_length((p_payload->'metadata')::text)>4096 THEN RAISE EXCEPTION 'chapter_diagnostic_invalid' USING ERRCODE='22023'; END IF;
   INSERT INTO public.listing_chapter_diagnostics(attempt_id,metadata) VALUES(a.id,p_payload->'metadata')
   ON CONFLICT(attempt_id) DO UPDATE SET metadata=listing_chapter_diagnostics.metadata||EXCLUDED.metadata;
   RETURN '{}'::jsonb;
 ELSIF p_action='register' THEN
   IF jsonb_typeof(p_payload->'execution') IS DISTINCT FROM 'object' THEN RAISE EXCEPTION 'chapter_execution_invalid' USING ERRCODE='22023'; END IF;
   UPDATE public.listing_chapter_attempts SET execution=p_payload->'execution' WHERE id=a.id AND execution IS NULL;
   RETURN '{}'::jsonb;
 ELSIF p_action='input' THEN
   IF a.started_at IS NULL THEN RAISE EXCEPTION 'chapter_not_started' USING ERRCODE='42501'; END IF;
   RETURN jsonb_build_object('bucket',v.bucket,'path',v.path,'bytes',v.bytes,'checksum',v.checksum_sha256);
 ELSIF p_action='start' THEN
   IF p.engine_hash IS DISTINCT FROM p_payload->>'engineHash' THEN RAISE EXCEPTION 'chapter_worker_release_mismatch' USING ERRCODE='42501'; END IF;
   IF a.started_at IS NOT NULL THEN RETURN NULL; END IF;
   UPDATE public.listing_chapter_attempts SET started_at=now(),lease_until=now()+interval '120 seconds' WHERE id=a.id;
   UPDATE public.listing_chapter_jobs SET state='processing' WHERE id=j.id;
   RETURN jsonb_build_object('bytes',v.bytes,'request',jsonb_build_object('schemaVersion',1,'inputId',j.asset_id,
     'outputRevision',r.id,'checksum',j.checksum,'durationMs',r.verified_output_duration_ms,'recipe',p.recipe));
 ELSIF p_action='heartbeat' THEN
   IF a.started_at IS NULL OR a.started_at<now()-interval '20 minutes' THEN RETURN '{"renewed":false}'::jsonb; END IF;
   UPDATE public.listing_chapter_attempts SET lease_until=now()+interval '120 seconds' WHERE id=a.id;
   RETURN '{"renewed":true}'::jsonb;
 ELSIF p_action='fail' THEN
   IF p_payload ? 'diagnostic' AND NOT public.validate_listing_chapter_decoder_diagnostic(p_payload->'diagnostic') THEN RAISE EXCEPTION 'chapter_diagnostic_invalid' USING ERRCODE='22023'; END IF;
   INSERT INTO public.listing_chapter_diagnostics(attempt_id,metadata)
    VALUES(a.id,jsonb_build_object('code',left(p_payload->>'code',100)) || CASE WHEN p_payload ? 'diagnostic' THEN jsonb_build_object('decoder',p_payload->'diagnostic') ELSE '{}'::jsonb END)
    ON CONFLICT(attempt_id) DO UPDATE SET metadata=listing_chapter_diagnostics.metadata||EXCLUDED.metadata;
   UPDATE public.listing_chapter_attempts SET finished_at=now() WHERE id=a.id;
   UPDATE public.listing_chapter_jobs SET state=CASE WHEN attempts<3 AND p_payload->>'retryable'='true' THEN 'queued' ELSE 'failed' END,
     next_at=now()+CASE WHEN attempts=1 THEN interval '1 minute' ELSE interval '5 minutes' END,
     failure_code=left(p_payload->>'code',100) WHERE id=j.id;
   RETURN '{}'::jsonb;
 ELSIF p_action='complete' THEN
   output:=p_payload->'result';
   IF a.started_at IS NULL OR a.started_at<now()-interval '20 minutes'
     OR output->>'inputId' IS DISTINCT FROM j.asset_id::text OR output->>'outputRevision' IS DISTINCT FROM r.id::text
     OR output->>'checksum' IS DISTINCT FROM j.checksum OR output->>'configHash' IS DISTINCT FROM j.config_hash
     OR (output->>'durationMs')::integer IS DISTINCT FROM r.verified_output_duration_ms
     OR NOT public.validate_listing_chapter_set(output->'chapters',r.verified_output_duration_ms)
     THEN RAISE EXCEPTION 'chapter_result_invalid' USING ERRCODE='22023'; END IF;
   INSERT INTO public.listing_chapter_diagnostics(attempt_id,metadata) VALUES(a.id,jsonb_build_object(
     'elapsedSeconds',output->'elapsedSeconds','analyzedFrames',output->'analyzedFrames','refinementLimited',output->'refinementLimited')) ON CONFLICT DO NOTHING;
   UPDATE public.listing_chapter_jobs SET state='ready',result=output,completed_at=now() WHERE id=j.id;
   UPDATE public.listing_chapter_attempts SET finished_at=now() WHERE id=a.id;
   PERFORM public.promote_listing_chapters(j.config_hash);
   RETURN '{"completed":true}'::jsonb;
 END IF;
 RAISE EXCEPTION 'chapter_control_action_invalid' USING ERRCODE='22023';
END $$;


-- Preserve authoring authorization while using the same bounded retry implementation.
DO $patch$ DECLARE f regprocedure; definition text; replacement text; BEGIN
 SELECT p.oid::regprocedure INTO STRICT f FROM pg_proc p JOIN pg_namespace n ON n.oid=p.pronamespace WHERE n.nspname='public' AND p.proname='listing_chapter_edit';
 definition:=pg_get_functiondef(f);
 replacement:=regexp_replace(definition,
  'PERFORM public.enqueue_listing_chapters\(p_revision\);[[:space:]]*UPDATE public.listing_chapter_jobs SET state=''queued'',next_at=now\(\),attempts=0,failure_code=NULL[[:space:]]*WHERE output_revision_id=p_revision AND state=''failed'' AND created_at>now\(\)-interval ''30 days'';',
  'PERFORM public.retry_listing_chapter_job(j.id,p.engine_hash) FROM public.listing_chapter_jobs j JOIN public.listing_chapter_policies p ON p.config_hash=j.config_hash WHERE j.output_revision_id=p_revision AND j.state=''failed'';');
 IF replacement=definition THEN RAISE EXCEPTION 'chapter_authoring_retry_contract_changed'; END IF;
 EXECUTE replacement;
END $patch$;
COMMIT;
