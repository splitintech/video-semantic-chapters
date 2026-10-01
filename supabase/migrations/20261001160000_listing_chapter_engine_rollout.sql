BEGIN;
SET LOCAL lock_timeout='5s';
CREATE TABLE public.listing_chapter_engine_releases (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 config_hash text NOT NULL REFERENCES public.listing_chapter_policies(config_hash),
 previous_hash text NOT NULL, engine_hash text NOT NULL,
 reason text NOT NULL CHECK(length(reason) BETWEEN 1 AND 500),
 created_at timestamptz NOT NULL DEFAULT now()
);
ALTER TABLE public.listing_chapter_engine_releases ENABLE ROW LEVEL SECURITY;
REVOKE ALL ON public.listing_chapter_engine_releases FROM PUBLIC,anon,authenticated;
GRANT SELECT,INSERT ON public.listing_chapter_engine_releases TO service_role;
CREATE TRIGGER listing_chapter_engine_release_immutable BEFORE UPDATE OR DELETE ON public.listing_chapter_engine_releases
FOR EACH ROW EXECUTE FUNCTION public.listing_chapter_immutable();
DO $$ DECLARE definition text; replacement text; BEGIN
 definition:=pg_get_functiondef('public.listing_chapter_immutable()'::regprocedure);
 replacement:=replace(definition,'OR NEW.engine_hash IS DISTINCT FROM OLD.engine_hash THEN',
 'OR (NEW.engine_hash IS DISTINCT FROM OLD.engine_hash AND (
     current_setting(''app.chapter_engine_rollout'',true) IS DISTINCT FROM ''true''
     OR OLD.admission_enabled OR NEW.admission_enabled OR NEW.auto_publish
     OR EXISTS(SELECT 1 FROM public.listing_chapter_attempts a JOIN public.listing_chapter_jobs j ON j.id=a.job_id
        WHERE j.config_hash=OLD.config_hash AND a.finished_at IS NULL))) THEN');
 IF replacement=definition THEN RAISE EXCEPTION 'chapter_engine_guard_contract_changed'; END IF;
 EXECUTE replacement;
END $$;
CREATE FUNCTION public.rollout_listing_chapter_engine(p_config text,p_expected text,p_engine text,p_reason text) RETURNS void
LANGUAGE plpgsql SECURITY DEFINER SET search_path='' AS $$
DECLARE p public.listing_chapter_policies;
BEGIN
 -- Exclude a concurrently reserved attempt while changing its required engine.
 LOCK TABLE public.listing_chapter_attempts IN SHARE ROW EXCLUSIVE MODE;
 SELECT * INTO p FROM public.listing_chapter_policies WHERE config_hash=p_config FOR UPDATE;
 IF NOT FOUND OR p.engine_hash IS DISTINCT FROM p_expected OR p.admission_enabled OR p.auto_publish
  OR p_engine IS NULL OR p_engine!~'^[a-f0-9]{64}$' OR p_reason IS NULL OR length(p_reason) NOT BETWEEN 1 AND 500
  OR EXISTS(SELECT 1 FROM public.listing_chapter_attempts a JOIN public.listing_chapter_jobs j ON j.id=a.job_id
    WHERE j.config_hash=p_config AND a.finished_at IS NULL)
 THEN RAISE EXCEPTION 'chapter_engine_rollout_not_safe' USING ERRCODE='55000'; END IF;
 IF p_engine=p_expected THEN RETURN; END IF;
 PERFORM set_config('app.chapter_engine_rollout','true',true);
 UPDATE public.listing_chapter_policies SET engine_hash=p_engine,qualification_id=NULL,qualification=NULL,thresholds='{}' WHERE config_hash=p_config;
 PERFORM set_config('app.chapter_engine_rollout','false',true);
 INSERT INTO public.listing_chapter_engine_releases(config_hash,previous_hash,engine_hash,reason) VALUES(p_config,p_expected,p_engine,p_reason);
END $$;
REVOKE ALL ON FUNCTION public.rollout_listing_chapter_engine(text,text,text,text) FROM PUBLIC,anon,authenticated;
GRANT EXECUTE ON FUNCTION public.rollout_listing_chapter_engine(text,text,text,text) TO service_role;
COMMIT;
