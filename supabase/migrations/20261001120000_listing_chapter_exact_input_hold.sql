BEGIN;
SET LOCAL lock_timeout='5s';
ALTER TABLE public.listing_video_retention_holds ADD COLUMN object_manifest_id uuid REFERENCES public.listing_video_object_manifests(id);
CREATE INDEX listing_video_exact_active_holds ON public.listing_video_retention_holds(object_manifest_id) WHERE released_at IS NULL AND object_manifest_id IS NOT NULL;
CREATE OR REPLACE FUNCTION public.listing_video_has_retention_hold(p_listing uuid,p_asset uuid,p_revision uuid)
RETURNS boolean LANGUAGE plpgsql STABLE SECURITY DEFINER SET search_path='' AS $$
DECLARE dependency record; used boolean;
BEGIN
 IF EXISTS(SELECT 1 FROM public.listing_video_retention_holds h WHERE h.listing_id=p_listing AND h.released_at IS NULL AND h.object_manifest_id IS NULL
   AND (p_asset IS NULL OR h.asset_id IS NULL OR h.asset_id=p_asset)
   AND (p_revision IS NULL OR h.output_revision_id IS NULL OR h.output_revision_id=p_revision)) THEN RETURN true; END IF;
 -- Bounded, cycle-free traversal includes listing -> rentable space -> agreement
 -- and its payment records. Other/non-FK dependencies use the explicit registry.
 FOR dependency IN
  WITH RECURSIVE paths(relid,joins,depth,seen) AS (
   SELECT 'public.listings'::regclass::oid,''::text COLLATE "C",0,ARRAY['public.listings'::regclass::oid]
   UNION ALL
   SELECT f.conrelid,p.joins||format(' JOIN %I.%I d%s ON d%s.%I=d%s.%I',
     n.nspname,c.relname,p.depth+1,p.depth+1,a.attname,p.depth,r.attname),p.depth+1,p.seen||f.conrelid
   FROM paths p JOIN pg_catalog.pg_constraint f ON f.confrelid=p.relid AND f.contype='f'
   JOIN pg_catalog.pg_class c ON c.oid=f.conrelid JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
   JOIN pg_catalog.pg_attribute a ON a.attrelid=f.conrelid AND a.attnum=f.conkey[1]
   JOIN pg_catalog.pg_attribute r ON r.attrelid=f.confrelid AND r.attnum=f.confkey[1]
   WHERE p.depth<3 AND cardinality(f.conkey)=1 AND cardinality(f.confkey)=1
    AND n.nspname='public' AND NOT f.conrelid=ANY(p.seen)
  ) SELECT DISTINCT p.joins FROM paths p JOIN pg_catalog.pg_class c ON c.oid=p.relid
    WHERE p.depth>0 AND c.relname ~ '(agreement|lease|payment|reservation|application|booking|dispute|sign_session)'
 LOOP
  EXECUTE 'SELECT EXISTS(SELECT 1 FROM public.listings d0'||dependency.joins||' WHERE d0.id=$1)'
    INTO used USING p_listing;
  IF used THEN RETURN true; END IF;
 END LOOP;
 RETURN false;
END $$;

CREATE OR REPLACE FUNCTION public.guard_listing_media_retention_hold() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
BEGIN
 IF NEW.released_at IS NOT NULL THEN RETURN NEW; END IF;
 IF NEW.object_manifest_id IS NOT NULL THEN
   PERFORM 1 FROM public.listing_video_object_manifests m
    WHERE m.id=NEW.object_manifest_id AND m.listing_id=NEW.listing_id
      AND m.asset_id=NEW.asset_id AND m.output_revision_id=NEW.output_revision_id
      AND m.object_kind='rendition' AND m.state IN ('retained','purge_pending') FOR UPDATE;
   IF NOT FOUND THEN RAISE EXCEPTION 'chapter_input_not_retainable'; END IF;
   RETURN NEW;
 END IF;
 -- Serialize new holds with cleanup claims. Once deletion has been claimed,
 -- reject a late hold rather than promising retention of a possibly removed file.
 PERFORM 1 FROM public.listing_video_object_manifests m WHERE m.listing_id=NEW.listing_id
  AND (NEW.asset_id IS NULL OR m.asset_id=NEW.asset_id)
  AND (NEW.output_revision_id IS NULL OR m.output_revision_id=NEW.output_revision_id)
  ORDER BY m.id FOR UPDATE;
 PERFORM 1 FROM public.listing_video_caption_object_manifests m WHERE m.listing_id=NEW.listing_id
  AND (NEW.asset_id IS NULL OR m.asset_id=NEW.asset_id)
  AND (NEW.output_revision_id IS NULL OR m.output_revision_id=NEW.output_revision_id)
  ORDER BY m.id FOR UPDATE;
 IF EXISTS(SELECT 1 FROM public.listing_video_object_manifests m WHERE m.listing_id=NEW.listing_id
   AND (NEW.asset_id IS NULL OR m.asset_id=NEW.asset_id)
   AND (NEW.output_revision_id IS NULL OR m.output_revision_id=NEW.output_revision_id) AND m.state IN ('purging','purged'))
 OR EXISTS(SELECT 1 FROM public.listing_video_caption_object_manifests m WHERE m.listing_id=NEW.listing_id
   AND (NEW.asset_id IS NULL OR m.asset_id=NEW.asset_id)
   AND (NEW.output_revision_id IS NULL OR m.output_revision_id=NEW.output_revision_id) AND m.state IN ('purging','purged'))
 THEN RAISE EXCEPTION 'listing_media_hold_too_late'; END IF;
 RETURN NEW;
END $$;

CREATE FUNCTION public.listing_video_has_retention_hold(p_listing uuid,p_asset uuid,p_revision uuid,p_manifest uuid)
RETURNS boolean LANGUAGE sql STABLE SECURITY DEFINER SET search_path='' AS $$
 SELECT public.listing_video_has_retention_hold(p_listing,p_asset,p_revision)
 OR EXISTS(SELECT 1 FROM public.listing_video_retention_holds h WHERE h.object_manifest_id=p_manifest AND h.released_at IS NULL)
$$;
REVOKE ALL ON FUNCTION public.listing_video_has_retention_hold(uuid,uuid,uuid,uuid) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.listing_video_has_retention_hold(uuid,uuid,uuid,uuid) TO service_role;
-- Change only video cleanup checks; caption and broad dependency holds are unchanged.
DO $patch$ DECLARE target regprocedure; definition text; BEGIN
 FOREACH target IN ARRAY ARRAY['public.authorize_listing_media_cleanup(text,uuid,text,uuid)'::regprocedure,
 'public.claim_listing_video_object_cleanup(text,integer)'::regprocedure] LOOP
  definition:=pg_get_functiondef(target);
  definition:=replace(definition,'listing_video_has_retention_hold(m.listing_id,m.asset_id,m.output_revision_id)',
    'listing_video_has_retention_hold(m.listing_id,m.asset_id,m.output_revision_id,m.id)');
  definition:=replace(definition,'listing_video_has_retention_hold(manifest.listing_id,manifest.asset_id,manifest.output_revision_id)',
    'listing_video_has_retention_hold(manifest.listing_id,manifest.asset_id,manifest.output_revision_id,manifest.id)');
  IF definition=pg_get_functiondef(target) THEN RAISE EXCEPTION 'cleanup_contract_changed'; END IF;
  EXECUTE definition;
 END LOOP;
END $patch$;
CREATE OR REPLACE FUNCTION public.listing_chapter_job_hold() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE selected_manifest uuid;
BEGIN
 IF NEW.state IN ('queued','dispatching','processing') THEN
  SELECT m.id INTO selected_manifest FROM public.listing_video_variants v
    JOIN public.listing_video_object_manifests m ON m.bucket=v.bucket AND m.object_path=v.path
      AND m.asset_id=v.asset_id AND m.output_revision_id=v.output_revision_id
    WHERE v.id=NEW.variant_id AND v.asset_id=NEW.asset_id AND v.output_revision_id=NEW.output_revision_id
      AND m.listing_id=NEW.listing_id AND m.object_kind='rendition' AND m.state IN ('retained','purge_pending')
      AND v.verified_at IS NOT NULL AND v.timeline_compatible AND v.checksum_sha256=NEW.checksum
    FOR UPDATE OF m;
  IF selected_manifest IS NULL THEN RAISE EXCEPTION 'chapter_input_not_retainable'; END IF;
  INSERT INTO public.listing_video_retention_holds(listing_id,asset_id,output_revision_id,object_manifest_id,reference_type,reference_id,reason)
   VALUES(NEW.listing_id,NEW.asset_id,NEW.output_revision_id,selected_manifest,'semantic_chapter_job',NEW.id::text,'Pending chapter analysis input')
   ON CONFLICT(listing_id,reference_type,reference_id) DO UPDATE SET object_manifest_id=EXCLUDED.object_manifest_id,released_at=NULL;
 ELSE
  UPDATE public.listing_video_retention_holds SET released_at=now() WHERE listing_id=NEW.listing_id
    AND reference_type='semantic_chapter_job' AND reference_id=NEW.id::text AND released_at IS NULL;
 END IF;
 RETURN NEW;
END $$;
CREATE OR REPLACE FUNCTION public.enqueue_listing_chapters(p_revision uuid) RETURNS integer
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE n integer;
BEGIN
 INSERT INTO public.listing_chapter_jobs(listing_id,asset_id,output_revision_id,variant_id,checksum,config_hash)
 SELECT a.listing_id,r.asset_id,r.id,v.id,v.checksum_sha256,p.config_hash
 FROM public.listing_video_output_revisions r JOIN public.listing_video_assets a ON a.id=r.asset_id
 JOIN public.listings listing ON listing.id=a.listing_id AND listing.media_retired_at IS NULL
 CROSS JOIN public.listing_chapter_policies p
 CROSS JOIN LATERAL(SELECT x.* FROM public.listing_video_variants x WHERE x.output_revision_id=r.id
   AND x.asset_id=r.asset_id AND x.format='mp4' AND x.verified_at IS NOT NULL AND x.timeline_compatible
   AND x.bytes>0 AND x.checksum_sha256 IS NOT NULL
   AND EXISTS(SELECT 1 FROM public.listing_video_object_manifests m WHERE m.bucket=x.bucket AND m.object_path=x.path
     AND m.asset_id=x.asset_id AND m.output_revision_id=x.output_revision_id AND m.listing_id=a.listing_id
     AND m.object_kind='rendition' AND m.state IN ('retained','purge_pending'))
   ORDER BY CASE WHEN LEAST(x.width,x.height)<=720 THEN 0 ELSE 1 END,
     CASE WHEN LEAST(x.width,x.height)<=720 THEN -LEAST(x.width,x.height) ELSE LEAST(x.width,x.height) END LIMIT 1) v
 WHERE r.id=p_revision AND r.state='ready' AND r.verified_output_duration_ms BETWEEN 1 AND 300000
   AND a.lifecycle_state IN ('current','candidate') AND p.admission_enabled
   AND (a.playable_output_revision_id=r.id OR a.lifecycle_state='candidate')
   AND (p.admit_all_revisions OR r.id=ANY(p.admitted_revision_ids))
 ON CONFLICT DO NOTHING;
 GET DIAGNOSTICS n=ROW_COUNT; RETURN n;
END $$;
COMMIT;
