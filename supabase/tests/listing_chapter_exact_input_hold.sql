\set ON_ERROR_STOP on
BEGIN;
SELECT set_config('request.jwt.claim.role','service_role',true);
SET CONSTRAINTS ALL DEFERRED;
CREATE FUNCTION pg_temp.chapter_assert(ok boolean,label text) RETURNS void LANGUAGE plpgsql AS $$
BEGIN IF NOT COALESCE(ok,false) THEN RAISE EXCEPTION '%',label; END IF; END $$;

DO $$
DECLARE owner_id uuid:=gen_random_uuid(); guide uuid:=gen_random_uuid(); manager uuid:=gen_random_uuid(); outsider uuid:=gen_random_uuid();
 listing uuid:=gen_random_uuid(); asset uuid:=gen_random_uuid(); revision uuid:=gen_random_uuid(); variant uuid:=gen_random_uuid();
 space uuid:=gen_random_uuid(); media_attempt uuid:=gen_random_uuid(); attempt jsonb; second_attempt jsonb; result jsonb; draft jsonb;
 chapters jsonb:='[{"id":"k","areaType":"kitchen","label":"Kitchen","startMs":0,"endMs":12000,"evidenceScore":0.9,"source":"machine"}]';
BEGIN
 INSERT INTO auth.users(id) VALUES(owner_id),(guide),(manager),(outsider);
 INSERT INTO public.profiles(id) VALUES(owner_id),(guide),(manager),(outsider);
 INSERT INTO public.listings(id,slug,owner_id,guide_id,is_published,status,title,location,monthly_rent)
 VALUES(listing,'chapter-fixture',owner_id,guide,true,'published','Test','Test',1000);
 SELECT id INTO space FROM public.rentable_spaces WHERE listing_id=listing;
 IF space IS NULL THEN
   INSERT INTO public.rentable_spaces(id,listing_id,owner_user_id) VALUES(gen_random_uuid(),listing,owner_id) RETURNING id INTO space;
 END IF;
 INSERT INTO public.rentable_space_manager_assignments(rentable_space_id,owner_user_id,manager_user_id,manager_email,status)
 VALUES(space,owner_id,manager,'test@example.invalid','accepted');
 INSERT INTO public.listing_video_assets(id,listing_id,owner_user_id,raw_bucket,raw_path,status,duration_ms,is_current,lifecycle_state,revision_sequence)
 VALUES(asset,listing,owner_id,'home_videos',owner_id::text||'/listing-video/chapter-source.mp4','ready',12000,true,'current',1);
 INSERT INTO public.listing_video_output_revisions(id,asset_id,revision_number,state,source_bucket,source_path,
 source_checksum_sha256,source_bytes,source_duration_ms,source_has_audio,source_video_stream_index,source_audio_stream_index,
 source_video_start_ms,source_audio_start_ms,requested_trim_start_ms,effective_trim_start_ms,effective_trim_end_ms,
 audio_treatment,output_has_audio,rendition_recipe,recipe_version,input_identity_sha256,timelines_compatible,
 verified_output_duration_ms,transcription_rendition,transcription_variant_id,input_committed_at,ready_at)
 VALUES(revision,asset,1,'ready','home_videos',owner_id::text||'/listing-video/chapter-source.mp4',repeat('a',64),1000,12000,true,0,1,0,0,0,0,12000,
 'preserve',true,'listing-mp4-ladder-v2',2,repeat('b',64),true,12000,'480p',variant,now(),now());
 INSERT INTO public.listing_video_variants(id,asset_id,output_revision_id,attempt_token,rendition,format,bucket,path,width,height,
 bytes,checksum_sha256,duration_ms,video_start_ms,audio_start_ms,has_audio,timeline_compatible,verified_at)
 VALUES(variant,asset,revision,media_attempt,'480p','mp4','home_videos','renditions/'||listing||'/'||asset||'/outputs/'||revision||'/attempts/'||media_attempt||'/480p.mp4',480,854,
 1000,repeat('c',64),12000,0,0,true,true,now());
 PERFORM set_config('app.listing_video_revision_transition','true',true);
 UPDATE public.listing_video_assets SET playable_output_revision_id=revision WHERE id=asset;
 PERFORM set_config('app.listing_video_revision_transition','false',true);

 UPDATE public.listing_video_object_manifests SET state='retained' WHERE output_revision_id=revision;
 INSERT INTO public.listing_video_object_manifests(listing_id,asset_id,output_revision_id,attempt_token,object_kind,bucket,object_path,state,purged_at) VALUES(listing,asset,revision,media_attempt,'rendition','home_videos','renditions/'||listing||'/'||asset||'/outputs/'||revision||'/attempts/'||media_attempt||'/deleted.mp4','purged',now());
 INSERT INTO public.listing_chapter_policies(config_hash,recipe,admission_enabled) VALUES(repeat('d',64),'{}',true);
 PERFORM pg_temp.chapter_assert(public.enqueue_listing_chapters(revision)=0,'empty scope denies enqueue');
 PERFORM public.listing_chapter_control('reconcile','{}');
 PERFORM pg_temp.chapter_assert(NOT EXISTS(SELECT 1 FROM public.listing_chapter_jobs WHERE output_revision_id=revision),'unrestricted reconciliation respects empty scope');
 UPDATE public.listing_chapter_policies SET admitted_revision_ids=ARRAY[revision] WHERE config_hash=repeat('d',64);
 PERFORM public.listing_chapter_control('backfill',jsonb_build_object('listingIds',jsonb_build_array(listing)));
 PERFORM pg_temp.chapter_assert((SELECT count(*)=1 FROM public.listing_chapter_jobs WHERE output_revision_id=revision),'allowlisted revision admitted once');
 UPDATE public.listing_chapter_policies SET admitted_revision_ids='{}' WHERE config_hash=repeat('d',64);
 PERFORM pg_temp.chapter_assert(public.listing_chapter_control('claim','{"provider":"modal"}') IS NULL,'scope revocation prevents claim');
 UPDATE public.listing_chapter_policies SET admitted_revision_ids=ARRAY[revision] WHERE config_hash=repeat('d',64);
 PERFORM pg_temp.chapter_assert(public.listing_chapter_control('claim','{"provider":"modal"}') IS NOT NULL,'scoped job claim succeeds');
 PERFORM pg_temp.chapter_assert((public.listing_chapter_control('metrics','{}')->>'scopeEnforced')::boolean,'scope capability advertised');

 PERFORM pg_temp.chapter_assert((SELECT object_manifest_id IS NOT NULL FROM public.listing_video_retention_holds WHERE listing_id=listing AND reference_type='semantic_chapter_job'),'exact object retained');
 UPDATE public.listing_video_object_manifests SET state='purge_pending',next_cleanup_at=now()-interval '1 minute' WHERE output_revision_id=revision AND state='retained';
 PERFORM public.claim_listing_video_object_cleanup('test-cleaner',100);
 PERFORM pg_temp.chapter_assert(NOT EXISTS(SELECT 1 FROM public.listing_video_object_manifests WHERE output_revision_id=revision AND state='purging'),'active job protects exact input');
 UPDATE public.listing_chapter_jobs SET state='failed' WHERE output_revision_id=revision;
 PERFORM pg_temp.chapter_assert(NOT EXISTS(SELECT 1 FROM public.listing_video_retention_holds WHERE listing_id=listing AND released_at IS NULL),'terminal job releases hold');
 PERFORM public.claim_listing_video_object_cleanup('test-cleaner',100);
 BEGIN
  UPDATE public.listing_chapter_jobs SET state='queued' WHERE output_revision_id=revision;
  RAISE EXCEPTION 'expected hold rejection';
 EXCEPTION WHEN OTHERS THEN
  IF SQLERRM<>'chapter_input_not_retainable' THEN RAISE; END IF;
 END;
 PERFORM pg_temp.chapter_assert(EXISTS(SELECT 1 FROM public.listing_video_object_manifests WHERE output_revision_id=revision AND state='purged'),'purged history unchanged');
END $$;
ROLLBACK;
