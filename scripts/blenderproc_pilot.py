"""Standalone optional BlenderProc workflow; core CLI/runtime remains unchanged."""
import argparse
from pathlib import Path
import json
from dataset_generator_m1.blender_pilot import prepare,run_study,export_study,report,fetch_assets,bridge_composers

parser=argparse.ArgumentParser(description=__doc__)
sub=parser.add_subparsers(dest='command',required=True)
p=sub.add_parser('bridge');p.add_argument('--assets-dir',required=True);p.add_argument('--foreground-dir',required=True);p.add_argument('--output-dir',required=True);p.add_argument('--workers',type=int,default=1)
p=sub.add_parser('assets');p.add_argument('--manifest-dir',default='experiments/blenderproc/assets');p.add_argument('--output-dir',required=True)
p=sub.add_parser('profiles');p.add_argument('--policy')
p=sub.add_parser('bundle');p.add_argument('--config',required=True);p.add_argument('--output-file',required=True)
p=sub.add_parser('prepare');p.add_argument('--config',required=True);p.add_argument('--output-dir',required=True)
p.add_argument('--bag-library', help='Prepare the 100-scene Lipobag OBB pilot using a baked library')
p.add_argument('--bag-policy', choices=['legacy','distinct','balanced'])
p.add_argument('--bag-expanded', action='store_true', help='Use extra camera and material variation')
p=sub.add_parser('export-obb');p.add_argument('--study',required=True);p.add_argument('--output-dir',required=True)
p=sub.add_parser('render');p.add_argument('--output-dir',required=True);p.add_argument('--blenderproc',required=True);p.add_argument('--blender-install-path',required=True);p.add_argument('--jobs',nargs='*')
p=sub.add_parser('export');p.add_argument('--output-dir',required=True);p.add_argument('--yolo',action='store_true')
p=sub.add_parser('report');p.add_argument('--output-dir',required=True)
args=parser.parse_args()
if args.command=='profiles':
    from dataset_generator_m1.blender_execution import load_catalog
    result=load_catalog(args.policy).model_dump(mode='json')
elif args.command=='bundle':
    from dataset_generator_m1.blender_bundle import build_bundle
    result=build_bundle(args.config,args.output_file)
elif args.command=='bridge':result=bridge_composers(args.assets_dir,args.foreground_dir,args.output_dir,workers=args.workers)
elif args.command=='assets':result=fetch_assets(args.manifest_dir,args.output_dir)
elif args.command=='prepare':
    if args.bag_expanded and not args.bag_policy:
        parser.error('--bag-expanded requires --bag-policy')
    if args.bag_policy and not args.bag_library:
        parser.error('--bag-policy requires --bag-library')
    if args.bag_library:
        from dataset_generator_m1.bag_pilot import prepare_bags
        value=prepare_bags(args.config,args.bag_library,args.output_dir,policy=args.bag_policy,expanded=args.bag_expanded)
    else:
        value=prepare(args.config,args.output_dir)
    result={'identity':value['identity'],'jobs':len(value['jobs'])}
elif args.command=='export-obb':
    from dataset_generator_m1.bag_export import export
    result=export(args.study,args.output_dir)
elif args.command=='render':result=run_study(args.output_dir,args.blenderproc,args.blender_install_path,job_ids=args.jobs)
elif args.command=='export':
    result=export_study(args.output_dir,yolo=args.yolo)
else:
    value=report(args.output_dir);result={key:value[key] for key in ('accepted','rejected','planned')}
print(json.dumps(result,indent=2))

if args.command=='render' and result['status'] not in {'complete','budget-limited'}:raise SystemExit(1)
