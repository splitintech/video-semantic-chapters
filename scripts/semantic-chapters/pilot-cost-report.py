"""Separate reserved budget, requested-resource estimates and provider evidence."""
import argparse,json
from datetime import datetime,timezone
from decimal import Decimal
from collections import defaultdict
from pathlib import Path

def report(state,billing,rates,worker_app,diagnostic_apps,dispatcher_app):
    rate=(Decimal(str(rates['cpu_hour_cost']))*4+Decimal(str(rates['mem_gib_hour_cost']))*8)/3600
    attempts=[]
    for a in state['attempts']:
        duration=None
        if a['started'] and a['finished']:
            duration=(datetime.fromisoformat(a['finished'])-datetime.fromisoformat(a['started'])).total_seconds()
        metrics=a.get('diagnostics') or {}
        attempts.append({'attemptId':a['id'],'jobId':a['jobId'],'succeeded':any(j['id']==a['jobId'] and j['state']=='ready' and j['completedAt']==a['finished'] for j in state['jobs']),
            'processingSeconds':duration,'modelStartupSeconds':metrics.get('modelStartupSeconds'),
            'processingEstimateUsd':None if duration is None else float(rate*Decimal(str(duration))),
            'startupEstimateUsd':None if metrics.get('modelStartupSeconds') is None else float(rate*Decimal(str(metrics['modelStartupSeconds']))),
            'reservedUsd':a['reserved'],'reconciledUsd':a['actual']})
    known=defaultdict(Decimal);selected=[]
    for row in billing:
        app=row['object_id']
        if app not in {worker_app,dispatcher_app,*diagnostic_apps}:continue
        selected.append(row)
        key='worker_all_calls_including_startup' if app==worker_app else 'dispatcher_shared_overhead' if app==dispatcher_app else 'diagnostic_executions'
        known[key]+=Decimal(row['cost'])
    return {'capturedAt':datetime.now(timezone.utc).isoformat(),'budget':state['budget'],'attempts':attempts,
        'rateBasis':{'cpuCores':4,'memoryGiB':8,'cpuCoreHourUsd':rates['cpu_hour_cost'],'memoryGiBHourUsd':rates['mem_gib_hour_cost'],
                     'requestedResourceUsdPerSecond':float(rate),'note':'Requested-resource estimates exclude unmeasured initialization/idle/build/dispatcher time. Provider bills max(request, usage); these are not metered charges.'},
        'providerReportedToDateUsd':{key:float(value) for key,value in known.items()},
        'providerRows':selected,'billingReconciled':all(a['actual'] is not None for a in state['attempts']),
        'allocation':'No per-call allocation recorded. Provider hourly app/resource buckets may still change; all internal reservations remain until reconciliation.',
        'fiveMinuteQualification':'Not established by these two approximately 90-second videos.'}

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--state',type=Path,required=True);parser.add_argument('--billing',type=Path,required=True)
    parser.add_argument('--rates',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--worker-app',required=True);parser.add_argument('--dispatcher-app',required=True);parser.add_argument('--diagnostic-app',action='append',default=[])
    args=parser.parse_args()
    output=report(json.loads(args.state.read_text()),json.loads(args.billing.read_text()),json.loads(args.rates.read_text()),args.worker_app,args.diagnostic_app,args.dispatcher_app)
    args.output.write_text(json.dumps(output,indent=2)+'\n')
