import { spawn } from 'node:child_process';
export async function testCleanupRaces(connection,run) {
 run('psql',[...connection,'-f','supabase/tests/listing_chapter_cleanup_race_setup.sql']);
 const session=(sql,onLocked)=>new Promise((resolve,reject)=>{
  const child=spawn('psql',[...connection,'-At','-f','-'],{stdio:['pipe','pipe','pipe']});let output='',error='',notified=false;
  child.stdin.end("SET request.jwt.claim.role='service_role';\n"+sql.replaceAll(';',';\n'));
  const timer=setTimeout(()=>{child.kill('SIGKILL');reject(new Error('cleanup race session timed out'));},15000);
  child.stdout.on('data',data=>{output+=data;if(!notified&&output.includes('locked')){notified=true;onLocked?.();}});
  child.stderr.on('data',data=>error+=data);
  child.on('error',reject);child.on('close',code=>{clearTimeout(timer);code===0?resolve(output):reject(new Error(error));});
 });
 let locked;const ready=new Promise(resolve=>locked=resolve);
 const hold=session("BEGIN;SELECT public.retry_listing_chapter_job(job_id,repeat('0',64)) FROM public.chapter_race_context;SELECT 'locked';SELECT pg_sleep(1);COMMIT;",locked);
 await Promise.race([ready,hold.then(output=>{throw new Error("hold session ended without synchronization marker: "+JSON.stringify(output));})]);
 const cleanup=await session("SELECT count(*) FROM public.claim_listing_video_object_cleanup('race-cleaner',100);");
 await hold;
 if(cleanup.trim().split('\n').at(-1)!=='0')throw new Error('cleanup claimed held input');
 run('psql',[...connection,'-c',"UPDATE public.listing_chapter_jobs SET state='failed' WHERE id IN (SELECT job_id FROM public.chapter_race_context);"]);
 let locked2;const ready2=new Promise(resolve=>locked2=resolve);
 const deletion=session("BEGIN;SELECT count(*) FROM public.claim_listing_video_object_cleanup('race-cleaner',100);SELECT 'locked';SELECT pg_sleep(1);COMMIT;",locked2);
 await Promise.race([ready2,deletion.then(()=>{throw new Error("cleanup session ended without synchronization marker");})]);
 const late=session("SELECT public.retry_listing_chapter_job(job_id,repeat('0',64)) FROM public.chapter_race_context;").then(()=>false,e=>e.message.includes('chapter_input_not_retainable'));
 await deletion;
 if(!await late)throw new Error('late hold failed to reject claimed deletion');
 console.log('chapter cleanup: hold-before-cleanup and cleanup-before-hold passed in separate sessions');
}
