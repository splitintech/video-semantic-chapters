BEGIN;
SET LOCAL lock_timeout='5s';
CREATE FUNCTION public.validate_listing_chapter_metrics(d jsonb) RETURNS boolean
LANGUAGE plpgsql IMMUTABLE SET search_path='' AS $$
DECLARE k text; v jsonb;
BEGIN
 IF jsonb_typeof(d) IS DISTINCT FROM 'object' OR octet_length(d::text)>2048 THEN RETURN false; END IF;
 FOR k,v IN SELECT * FROM jsonb_each(d) LOOP
  IF k<>ALL(ARRAY['transferSeconds','integritySeconds','probeSeconds','coarseExtractionSeconds','refinementExtractionSeconds',
   'analysisSeconds','modelStartupSeconds','analyzedFrames','availableMemoryBytes','availableDiskBytes','peakRssBytes',
   'peakDiskBytes','peakGpuBytes','resourceSamples','elapsedSeconds']) THEN RETURN false; END IF;
  IF v='null'::jsonb THEN CONTINUE; END IF;
  IF jsonb_typeof(v)<>'number' OR (v::text)::numeric<0 THEN RETURN false; END IF;
  IF k NOT LIKE '%Seconds' AND (v::text)!~'^[0-9]+$' THEN RETURN false; END IF;
  IF k='analyzedFrames' AND (v::text)::numeric>1200 THEN RETURN false; END IF;
 END LOOP;
 RETURN true;
END $$;
REVOKE ALL ON FUNCTION public.validate_listing_chapter_metrics(jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.validate_listing_chapter_metrics(jsonb) TO service_role;
DO $$
DECLARE definition text; replacement text;
BEGIN
 definition:=pg_get_functiondef('public.listing_chapter_control(text,jsonb)'::regprocedure);
 replacement:=replace(definition,
 'IF jsonb_typeof(p_payload->''metadata'') IS DISTINCT FROM ''object'' OR octet_length((p_payload->''metadata'')::text)>4096 THEN',
 'IF NOT public.validate_listing_chapter_metrics(p_payload->''metadata'') THEN');
 replacement:=replace(replacement,
 'ELSIF p_action=''fail'' THEN',
 'ELSIF p_action=''fail'' THEN
   IF p_payload ? ''metrics'' AND NOT public.validate_listing_chapter_metrics(p_payload->''metrics'') THEN RAISE EXCEPTION ''chapter_diagnostic_invalid'' USING ERRCODE=''22023''; END IF;');
 replacement:=replace(replacement,
 'VALUES(a.id,jsonb_build_object(''code'',left(p_payload->>''code'',100)) || CASE',
 'VALUES(a.id,coalesce(p_payload->''metrics'',''{}''::jsonb)||jsonb_build_object(''code'',left(p_payload->>''code'',100)) || CASE');
 IF replacement=definition THEN RAISE EXCEPTION 'chapter_control_contract_changed'; END IF;
 EXECUTE replacement;
END $$;
-- Keep the aggregate diagnostic below the original database bound, including
-- JSON escaping. Trim only sanitized stderr when measurements need headroom.
CREATE FUNCTION public.bound_listing_chapter_diagnostic() RETURNS trigger
LANGUAGE plpgsql SET search_path='' AS $$
BEGIN
 WHILE octet_length(NEW.metadata::text)>4096 AND length(NEW.metadata#>>'{decoder,stderrTail}')>0 LOOP
  NEW.metadata:=jsonb_set(jsonb_set(NEW.metadata,'{decoder,stderrTail}',to_jsonb(substr(NEW.metadata#>>'{decoder,stderrTail}',129))),'{decoder,truncated}','true');
 END LOOP;
 IF octet_length(NEW.metadata::text)>4096 THEN RAISE EXCEPTION 'chapter_diagnostic_invalid' USING ERRCODE='22023'; END IF;
 RETURN NEW;
END $$;
REVOKE ALL ON FUNCTION public.bound_listing_chapter_diagnostic() FROM PUBLIC,anon,authenticated;
CREATE TRIGGER listing_chapter_diagnostic_bound BEFORE INSERT OR UPDATE ON public.listing_chapter_diagnostics
FOR EACH ROW EXECUTE FUNCTION public.bound_listing_chapter_diagnostic();
CREATE FUNCTION public.reserve_listing_chapter_operator_run(p_id uuid,p_purpose text,p_usd numeric) RETURNS uuid
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE b public.listing_chapter_budget; existing public.listing_chapter_operator_runs;
BEGIN
 SELECT * INTO b FROM public.listing_chapter_budget FOR UPDATE;
 SELECT * INTO existing FROM public.listing_chapter_operator_runs WHERE id=p_id;
 IF FOUND THEN
  IF existing.reserved_usd IS DISTINCT FROM p_usd OR existing.purpose IS DISTINCT FROM p_purpose THEN RAISE EXCEPTION 'chapter_reservation_conflict' USING ERRCODE='40001'; END IF;
  RETURN p_id;
 END IF;
 IF p_usd IS NULL OR p_usd<=0 OR p_usd::text IN ('NaN','Infinity','-Infinity') OR length(p_purpose) NOT BETWEEN 1 AND 200 OR p_purpose IS NULL
  OR b.spent_usd+b.reserved_usd+p_usd>b.limit_usd THEN RAISE EXCEPTION 'chapter_budget_exceeded' USING ERRCODE='55000'; END IF;
 INSERT INTO public.listing_chapter_operator_runs(id,purpose,provider,reserved_usd) VALUES(p_id,p_purpose,'modal',p_usd);
 UPDATE public.listing_chapter_budget SET reserved_usd=reserved_usd+p_usd;
 RETURN p_id;
END $$;
CREATE FUNCTION public.reconcile_listing_chapter_operator_run(p_id uuid,p_actual numeric,p_evidence jsonb) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE r public.listing_chapter_operator_runs;
BEGIN
 PERFORM 1 FROM public.listing_chapter_budget FOR UPDATE;
 SELECT * INTO r FROM public.listing_chapter_operator_runs WHERE id=p_id FOR UPDATE;
 IF NOT FOUND OR r.finished_at IS NULL OR p_actual IS NULL OR p_actual<0 OR p_actual::text IN ('NaN','Infinity','-Infinity')
  OR jsonb_typeof(p_evidence) IS DISTINCT FROM 'object' OR length(p_evidence->>'billingReference') NOT BETWEEN 1 AND 500
  OR p_evidence->>'billingReference' IS NULL THEN RAISE EXCEPTION 'chapter_billing_evidence_required' USING ERRCODE='22023'; END IF;
 IF r.reconciled_at IS NOT NULL THEN
  IF r.actual_usd IS DISTINCT FROM p_actual THEN RAISE EXCEPTION 'chapter_billing_conflict' USING ERRCODE='40001'; END IF;
  RETURN;
 END IF;
 UPDATE public.listing_chapter_budget SET reserved_usd=reserved_usd-r.reserved_usd,spent_usd=spent_usd+p_actual;
 UPDATE public.listing_chapter_operator_runs SET actual_usd=p_actual,reconciled_at=now(),evidence=evidence||p_evidence WHERE id=p_id;
END $$;
REVOKE ALL ON FUNCTION public.reserve_listing_chapter_operator_run(uuid,text,numeric),public.reconcile_listing_chapter_operator_run(uuid,numeric,jsonb) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.reserve_listing_chapter_operator_run(uuid,text,numeric),public.reconcile_listing_chapter_operator_run(uuid,numeric,jsonb) TO service_role;
COMMIT;
