"""Pure annotation/config/export checks require no Blender installation."""
import json
from pathlib import Path
import numpy as np
import pytest
from dataset_generator_m1 import blender_runner
from PIL import Image

from dataset_generator_m1.blender_pilot import Treatment, PilotConfig, annotation_rows, mask_rle, export_coco, export_yolo, digest_file, digest
from dataset_generator_m1.evaluation_io import instance_mask, prepare_dataset


def test_mask_rle_roundtrip_boxes_and_visibility_floor():
    for seed in range(8):
        mask=np.random.default_rng(seed).random((13,17))>.6
        assert np.array_equal(mask,instance_mask(mask_rle(mask),17,13))
    full=np.zeros((2,20,30),bool);full[:,2:12,4:14]=True
    visible=full.copy();visible[0,:7]=False;visible[1]=False
    rows=annotation_rows(visible,full,1)
    assert len(rows['visible'])==1
    assert rows['visible'][0]['bbox']==[4,7,10,5]
    assert rows['visible'][0]['visible_support_fraction']==.5
    visible[0,:11]=False
    with pytest.raises(ValueError,match='floor'):annotation_rows(visible,full,1)
    visible[0,0,0]=True
    with pytest.raises(ValueError,match='exceeds'):annotation_rows(visible,full,1)


def test_pilot_rejects_unknown_nonfinite_or_unbounded_options():
    with pytest.raises(ValueError):Treatment(id='unsafe/path')
    with pytest.raises(ValueError):Treatment(id='base',roughness=float('nan'))
    with pytest.raises(ValueError):Treatment(id='base',distortion=(1,0,0,0,0))
    with pytest.raises(ValueError):Treatment(id='base',unknown=1)


def fake_study(root):
    scene=root/'scenes'/'base';scene.mkdir(parents=True)
    image=np.full((32,48,3),120,np.uint8);Image.fromarray(image).save(scene/'rgb.png')
    full=np.zeros((1,32,48),bool);full[:,8:24,12:36]=True
    np.savez_compressed(scene/'masks.npz',visible=full,full=full)
    job={'id':'base','scene':{'negative':False},'scene_index':0}
    runtime={key:{} for key in ('config','artwork','grounds','environments')}
    contract={'jobs_sha256':digest([job]),'runtime_sha256':digest(runtime)};identity=digest(contract)
    row={'identity':identity,'job':job,'status':'accepted',
         'files':{f:digest_file(scene/f) for f in ('rgb.png','masks.npz')}}
    (scene/'result.json').write_text(json.dumps(row))
    (root/'study.json').write_text(json.dumps({'identity':identity,'contract':contract,'jobs':[job],**runtime}))
    return scene


def test_coco_bridge_and_optional_yolo_preserve_complete_labels(tmp_path):
    scene=fake_study(tmp_path)
    summary=export_coco(tmp_path)
    assert summary['images']==summary['instances']==1
    assert summary['export_seconds']>0
    prepared=prepare_dataset(tmp_path/'evaluation-visible.json',tmp_path/'prepared')
    assert prepared['domain']=='synthetic' and prepared['annotation_semantics']=='visible'
    statuses=export_yolo(tmp_path)
    assert all(v['status']=='complete' for v in statuses.values())
    for task in ('detection','segmentation'):
        assert (tmp_path/f'yolo-{task}'/'labels/1.txt').read_text().startswith('0 ')
    (scene/'rgb.png').write_bytes(b'changed')
    with pytest.raises(ValueError,match='checksum'):export_coco(tmp_path)


@pytest.mark.parametrize('outline_fails',[False,True])
def test_one_pixel_targets_convert_and_outline_failure_keeps_detection(tmp_path,monkeypatch,outline_fails):
    from dataset_generator_m1 import annotation_evidence
    if outline_fails:
        def fail(*_args,**_kwargs):raise ValueError('outline unavailable')
        monkeypatch.setattr(annotation_evidence,'polygonize_coverage',fail)
    scene=fake_study(tmp_path)
    mask=np.zeros((1,32,48),bool);mask[0,10,10]=True
    np.savez_compressed(scene/'masks.npz',visible=mask,full=mask)
    row=json.loads((scene/'result.json').read_text());row['files']['masks.npz']=digest_file(scene/'masks.npz')
    (scene/'result.json').write_text(json.dumps(row))
    export_coco(tmp_path);statuses=export_yolo(tmp_path)
    assert statuses['detection']['status']=='complete'
    assert statuses['segmentation']['status']==('unavailable' if outline_fails else 'complete')
    assert (tmp_path/'yolo-segmentation').exists() is not outline_fails
    assert (tmp_path/'coco-visible.json').exists()


def test_job_plan_tampering_and_checkpoint_file_set_are_rejected(tmp_path):
    from dataset_generator_m1.blender_pilot import load_study
    scene=fake_study(tmp_path)
    value=json.loads((tmp_path/'study.json').read_text());value['jobs'][0]['id']='changed'
    (tmp_path/'study.json').write_text(json.dumps(value))
    with pytest.raises(ValueError,match='changed'):load_study(tmp_path)


def test_bridge_uses_complete_typed_composers_and_only_color_maps(tmp_path):
    from dataset_generator_m1.blender_pilot import bridge_composers
    from dataset_generator_m1.config import load_profile
    assets=tmp_path/'assets';assets.mkdir()
    for name in ('Concrete034','Extra','Asphalt012','Ground068'):
        directory=assets/name;directory.mkdir();color=directory/'color.jpg';color.write_bytes(name.encode())
        (assets/(name+'.json')).write_text(json.dumps({'asset_id':name,'license':'CC0-1.0','maps':{'color':{'sha256':digest_file(color)}}}))
    (assets/'sky.json').write_text(json.dumps({'asset_id':'sky','license':'CC0-1.0','path':'sky.hdr'}))
    paths=bridge_composers(assets,tmp_path/'artwork',tmp_path/'composers',workers=2)
    profiles=[load_profile(p) for p in paths]
    assert profiles[0].profile.output.image_format=='png'
    assert set(profiles[0].profile.background_synthesis.recipe_weights)=={'planar'}
    assert [Path(p).parent.name for p in profiles[0].profile.assets.backgrounds.paths]==['Ground068','Asphalt012','Concrete034','Extra']
    assert profiles[1].profile.scene.foreground_resampling=='premultiplied'
    assert profiles[1].profile.scene.lighting is not None


def test_declared_schema_matches_model():
    schema=json.loads(Path('experiments/blenderproc/pilot.schema.json').read_text())
    assert schema==PilotConfig.model_json_schema()


@pytest.mark.parametrize('key',['config','artwork','grounds','environments'])
def test_runtime_payload_is_sealed(tmp_path,key):
    from dataset_generator_m1.blender_pilot import load_study
    fake_study(tmp_path)
    value=json.loads((tmp_path/'study.json').read_text());value[key]={'changed':True}
    (tmp_path/'study.json').write_text(json.dumps(value))
    with pytest.raises(ValueError,match='changed'):load_study(tmp_path)


def test_exports_refuse_active_renderer(tmp_path):
    from dataset_generator_m1.ownership import CoordinatorLease
    from dataset_generator_m1.blender_pilot import export_study
    fake_study(tmp_path)
    with CoordinatorLease(tmp_path):
        for export in (export_coco,export_yolo,lambda root:export_study(root,yolo=True)):
            with pytest.raises(RuntimeError,match='active coordinator'):export(tmp_path)


def test_prepared_input_and_host_source_changes_rejected(tmp_path,monkeypatch):
    from dataset_generator_m1 import blender_pilot as pilot
    pool=tmp_path/'pool';pool.mkdir()
    for name in ('run.json','samples.jsonl','art.png','color.jpg','sky.hdr'):(pool/name).write_bytes(b'original')
    sha=pilot.digest_file(pool/'art.png')
    study={'contract':{'harness_source_sha256':pilot.digest_file(pilot.__file__),
        'renderer_script_sha256':sha,'assets':[{'kind':'environment','manifest':{'sha256':sha}}],
        'reference':{'run_sha256':sha,'samples_sha256':sha}},
        'artwork':[{'path':str(pool/'art.png'),'sha256':sha}],
        'grounds':[{'maps':{'color':str(pool/'color.jpg')},'provenance':{'maps':{'color':{'sha256':sha}}}}],
        'environments':[str(pool/'sky.hdr')],'config':{'reference_pool':str(pool)}}
    monkeypatch.setattr(pilot,'reference_scenes',lambda path:None)
    renderer=pool/'renderer.py';renderer.write_bytes(b'original')
    pilot.validate_inputs(study,renderer)
    for name in ('run.json','samples.jsonl','art.png','color.jpg','sky.hdr','renderer.py'):
        (pool/name).write_bytes(b'changed')
        with pytest.raises(ValueError,match='changed'):pilot.validate_inputs(study,renderer)
        (pool/name).write_bytes(b'original')
    study['contract']['harness_source_sha256']='changed'
    with pytest.raises(ValueError,match='changed'):pilot.validate_inputs(study,renderer)


def test_export_freezes_missing_prepared_jobs_before_launch(tmp_path,monkeypatch):
    from dataset_generator_m1 import blender_pilot as pilot
    scene=fake_study(tmp_path)
    study=json.loads((tmp_path/'study.json').read_text())
    study['jobs'].append({'id':'later','scene':{'negative':False},'scene_index':1})
    study['contract']['jobs_sha256']=digest(study['jobs']);study['identity']=digest(study['contract'])
    row=json.loads((scene/'result.json').read_text());row['identity']=study['identity']
    (scene/'result.json').write_text(json.dumps(row));(tmp_path/'study.json').write_text(json.dumps(study))
    export_coco(tmp_path)
    monkeypatch.setattr(pilot,'validate_inputs',lambda *args:None)
    monkeypatch.setattr(blender_runner.subprocess,'Popen',lambda *args,**kwargs:pytest.fail('must not launch after freeze'))
    with pytest.raises(ValueError,match='frozen'):
        pilot.run_study(tmp_path,'unused','unused',job_ids=['later'])


def test_completed_study_returns_without_probing_or_launching(tmp_path,monkeypatch):
    from dataset_generator_m1 import blender_pilot as pilot
    fake_study(tmp_path)
    monkeypatch.setattr(pilot,'validate_inputs',lambda *args:None)
    monkeypatch.setattr(blender_runner.subprocess,'Popen',lambda *args,**kwargs:pytest.fail('completed study must not launch'))
    value=json.loads((tmp_path/'study.json').read_text());value['config']['study_seconds']=1
    value['contract']['runtime_sha256']=digest({key:value[key] for key in ('config','artwork','grounds','environments')});value['identity']=digest(value['contract'])
    (tmp_path/'study.json').write_text(json.dumps(value))
    record=json.loads((tmp_path/'scenes/base/result.json').read_text());record['identity']=value['identity'];(tmp_path/'scenes/base/result.json').write_text(json.dumps(record))
    # Existing historical completed studies remain readable without rendering new scenes.
    result=pilot.run_study(tmp_path,'unused','unused',job_ids=['base'])
    assert result['status']=='complete' and result['already_complete']


def test_stacked_diagnostic_is_not_in_normal_coco_or_yolo(tmp_path):
    import shutil
    scene=fake_study(tmp_path)
    diagnostic=tmp_path/'scenes'/'diagnostic-overlap'
    shutil.copytree(scene,diagnostic)
    study=json.loads((tmp_path/'study.json').read_text())
    job={'id':'diagnostic-overlap','case':'overlap','scene':{'negative':False},'scene_index':0}
    study['jobs'].append(job)
    study['contract']['jobs_sha256']=digest(study['jobs']);study['identity']=digest(study['contract'])
    for path,actual in ((scene,study['jobs'][0]),(diagnostic,job)):
        row=json.loads((path/'result.json').read_text());row['identity']=study['identity'];row['job']=actual
        (path/'result.json').write_text(json.dumps(row))
    (tmp_path/'study.json').write_text(json.dumps(study))
    summary=export_coco(tmp_path)
    normal=json.loads((tmp_path/'coco-visible.json').read_text())
    overlap=json.loads((tmp_path/'diagnostic-overlap-coco-visible.json').read_text())
    assert summary['images']==len(normal['images'])==1
    assert normal['categories']==[{'id':1,'name':'pad'}]
    assert overlap['categories']==[{'id':1,'name':'pad'}]
    assert [a['category_id'] for a in normal['annotations']]==[1]
    assert [a['category_id'] for a in overlap['annotations']]==[1]
    assert len(overlap['images'])==1 and 'diagnostic-overlap' in overlap['images'][0]['file_name']
    statuses=export_yolo(tmp_path)
    assert statuses['detection']['images']==1
    assert len(list((tmp_path/'yolo-detection'/'images').iterdir()))==1
    import yaml
    assert yaml.safe_load((tmp_path/'yolo-detection'/'data.yaml').read_text())['names']=={0:'pad'}


def test_export_preserves_original_ids_after_middle_footprint_drop(tmp_path):
    scene=fake_study(tmp_path)
    masks=np.zeros((2,32,48),bool);masks[0,1:5,2:6]=True;masks[1,10:14,20:24]=True
    np.savez_compressed(scene/'masks.npz',visible=masks,full=masks)
    row=json.loads((scene/'result.json').read_text())
    row['files']['masks.npz']=digest_file(scene/'masks.npz')
    row['placement_diagnostics']={'retained_original_indices':[0,2]}
    (scene/'result.json').write_text(json.dumps(row))
    export_coco(tmp_path)
    for semantics in ('visible','full'):
        labels=json.loads((tmp_path/f'coco-{semantics}.json').read_text())['annotations']
        assert [a['instance_id'] for a in labels]==[0,1]
        assert [a['original_instance_id'] for a in labels]==[0,2]
    with pytest.raises(ValueError,match='identity count'):
        annotation_rows(masks,masks,1,original_indices=[0])


def test_only_stacked_diagnostic_exports_without_ordinary_dataset(tmp_path):
    scene=fake_study(tmp_path)
    study=json.loads((tmp_path/'study.json').read_text())
    study['jobs'][0]['case']='overlap'
    study['contract']['jobs_sha256']=digest(study['jobs']);study['identity']=digest(study['contract'])
    row=json.loads((scene/'result.json').read_text());row['identity']=study['identity'];row['job']=study['jobs'][0]
    (scene/'result.json').write_text(json.dumps(row));(tmp_path/'study.json').write_text(json.dumps(study))
    from dataset_generator_m1.blender_pilot import export_study
    result=export_study(tmp_path,yolo=True)
    assert result['images']==0 and result['diagnostic_images']==1
    assert result['yolo']['status']=='unavailable'
    assert not (tmp_path/'coco-visible.json').exists()
    overlap=json.loads((tmp_path/'diagnostic-overlap-coco-visible.json').read_text())
    assert len(overlap['images'])==1
    assert overlap['categories']==[{'id':1,'name':'pad'}]
    assert overlap['annotations'][0]['category_id']==1


def _write_pad_reference_pool(pool_dir, classes, samples_spec):
    pool_dir.mkdir(parents=True, exist_ok=True)
    (pool_dir/'images').mkdir(exist_ok=True)
    (pool_dir/'qa').mkdir(exist_ok=True)
    (pool_dir/'qa/index.html').write_text('<html></html>')
    for name in ('rejections.jsonl','metrics.jsonl','control-events.jsonl'):
        (pool_dir/name).write_text('')
    (pool_dir/'control.json').write_text(json.dumps({'desired_state':'complete','actual_state':'complete'}))
    contract_hash='ref-contract'
    (pool_dir/'run.json').write_text(json.dumps({
        'schema_version':1,
        'contract_hash':contract_hash,
        'family':{'name':'landing-pad','classes':classes},
        'profile':{'run':{'num_images':len(samples_spec)},'output':{'image_size':[32,32]}},
    }))
    (pool_dir/'summary.json').write_text(json.dumps({
        'status':'complete','accepted_samples':len(samples_spec),'contract_hash':contract_hash,
    }))
    lines=[]
    for idx,item in enumerate(samples_spec):
        rel=f'images/{idx}.png'
        Image.fromarray(np.full((32,32,3),100,np.uint8)).save(pool_dir/rel)
        annotations=[]
        for inst_id,ann in enumerate(item.get('annotations',[])):
            entry={
                'instance_id':f'{idx}-{inst_id}',
                'class_name':ann['class_name'],
                'bbox':[4,4,20,20],
                'normalized_bbox':ann.get('normalized_bbox',[0.375,0.375,0.5,0.5]),
                'sampled_rotation_degrees':ann.get('angle',0.0),
                'source_content_hash':ann['source_content_hash'],
            }
            if 'class_id' in ann:
                entry['class_id']=ann['class_id']
            if 'source_asset' in ann and ann['source_asset'] is not None:
                entry['source_asset']=ann['source_asset']
            annotations.append(entry)
        lines.append(json.dumps({
            'sample_id':f's{idx}','image_path':rel,
            'intentional_negative':item.get('negative',False),
            'annotations':annotations,
        }))
    (pool_dir/'samples.jsonl').write_text('\n'.join(lines)+'\n')
    return pool_dir


def _write_pilot_inputs(root, *, reverse_artwork=False, artwork_names=('landing-base.png','takeoff-base.png')):
    root.mkdir(parents=True, exist_ok=True)
    landing=root/artwork_names[0]
    Image.fromarray(np.full((16,16,4),255,np.uint8)).save(landing)
    takeoff=root/artwork_names[1]
    Image.fromarray(np.full((12,16,3),254,np.uint8)).save(takeoff)
    ground_dir=root/'Ground068';ground_dir.mkdir(exist_ok=True)
    color=ground_dir/'color.jpg';color.write_bytes(b'ground-color')
    ground_manifest=root/'Ground068.json'
    ground_manifest.write_text(json.dumps({
        'asset_id':'Ground068','license':'CC0-1.0',
        'maps':{'color':{'sha256':digest_file(color)}},
    }))
    hdr=root/'sky.hdr';hdr.write_bytes(b'hdr-sky')
    env_manifest=root/'sky.json'
    env_manifest.write_text(json.dumps({'asset_id':'sky','license':'CC0-1.0','path':'sky.hdr','sha256':digest_file(hdr)}))
    artwork_pair=[takeoff,landing] if reverse_artwork else [landing,takeoff]
    return {
        'landing':landing,'takeoff':takeoff,
        'landing_sha':digest_file(landing),'takeoff_sha':digest_file(takeoff),
        'artwork':[str(p) for p in artwork_pair],
        'grounds':[{'material_file':str(ground_manifest)}],
        'environments':[str(env_manifest)],
    }


def _commit_scene_output(study_root, study, job, visible, full, *, retained_original_indices=None):
    from dataset_generator_m1.blender_execution import resolve_execution

    exec_path=study_root/'execution.json'
    if exec_path.exists():
        selection=json.loads(exec_path.read_text())['selection']
    else:
        hardware={'cpu_count':2,'devices':[],'environment':'local'}
        selection=resolve_execution(
            study['execution_catalog'],hardware,study['config']['resolution'],
            profile=study['config'].get('execution_profile','auto'),
            threads=study['config'].get('threads'),workers=study['config'].get('workers'),
        )
        exec_path.write_text(json.dumps({'study_identity':study['identity'],'selection':selection}))
    scene_dir=study_root/'scenes'/job['id']
    scene_dir.mkdir(parents=True, exist_ok=True)
    height,width=visible.shape[1:]
    Image.fromarray(np.full((height,width,3),128,np.uint8)).save(scene_dir/'rgb.png')
    np.savez_compressed(scene_dir/'masks.npz',visible=visible,full=full)
    row={
        'identity':study['identity'],
        'job':job,
        'status':'accepted',
        'execution':{'selection_identity':selection['identity']},
        'files':{f:digest_file(scene_dir/f) for f in ('rgb.png','masks.npz')},
    }
    if retained_original_indices is not None:
        row['placement_diagnostics']={'retained_original_indices':retained_original_indices}
    (scene_dir/'result.json').write_text(json.dumps(row))
    return scene_dir


def test_reference_scenes_canonical_and_historical_validation(tmp_path):
    from dataset_generator_m1.blender_pilot import reference_scenes

    canonical=_write_pad_reference_pool(tmp_path/'canon',['landing_base','takeoff_base'],[
        {'annotations':[
            {'class_id':0,'class_name':'landing_base','source_asset':'root0/landing-base.png','source_content_hash':'h0'},
            {'class_id':1,'class_name':'takeoff_base','source_asset':'root0/takeoff-base.png','source_content_hash':'h1'},
        ]},
    ])
    scenes,meta=reference_scenes(canonical)
    assert meta['source_family_classes']==['landing_base','takeoff_base']
    assert [(o['category_id'],o['class_name']) for o in scenes[0]['objects']]==[(0,'landing_base'),(1,'takeoff_base')]

    historical=_write_pad_reference_pool(tmp_path/'hist',['pad'],[
        {'annotations':[
            {'class_id':0,'class_name':'pad','source_asset':'root0/takeoff-base.png','source_content_hash':'h1'},
            {'class_id':0,'class_name':'pad','source_asset':'root0/landing-base.png','source_content_hash':'h0'},
        ]},
    ])
    h_scenes,h_meta=reference_scenes(historical)
    assert h_meta['source_family_classes']==['pad']
    assert [(o['category_id'],o['class_name']) for o in h_scenes[0]['objects']]==[(1,'takeoff_base'),(0,'landing_base')]

    bad_specs=[
        ('swapped',['takeoff_base','landing_base'],[{'annotations':[{'class_id':0,'class_name':'takeoff_base','source_asset':'root0/takeoff-base.png','source_content_hash':'h1'}]}],'canonical'),
        ('partial',['landing_base'],[{'annotations':[{'class_id':0,'class_name':'landing_base','source_asset':'root0/landing-base.png','source_content_hash':'h0'}]}],'canonical'),
        ('conflict-asset',['landing_base','takeoff_base'],[{'annotations':[{'class_id':0,'class_name':'landing_base','source_asset':'root0/takeoff-base.png','source_content_hash':'h0'}]}],'disagrees'),
        ('unknown-asset',['landing_base','takeoff_base'],[{'annotations':[{'class_id':0,'class_name':'landing_base','source_asset':'root0/custom.png','source_content_hash':'h0'}]}],'does not identify'),
        ('hash-collision',['landing_base','takeoff_base'],[{'annotations':[
            {'class_id':0,'class_name':'landing_base','source_asset':'root0/landing-base.png','source_content_hash':'same'},
            {'class_id':1,'class_name':'takeoff_base','source_asset':'root0/takeoff-base.png','source_content_hash':'same'},
        ]}],'multiple pad classes'),
        ('missing-sha',['landing_base','takeoff_base'],[{'annotations':[{'class_id':0,'class_name':'landing_base','source_asset':'root0/landing-base.png','source_content_hash':''}]}],'source_content_hash'),
        ('hist-missing-asset',['pad'],[{'annotations':[{'class_id':0,'class_name':'pad','source_content_hash':'h0'}]}],'cannot be mapped'),
        ('hist-unknown-asset',['pad'],[{'annotations':[{'class_id':0,'class_name':'pad','source_asset':'root0/synthetic-square.png','source_content_hash':'h0'}]}],'cannot be mapped'),
        ('hist-bad-class-id',['pad'],[{'annotations':[{'class_id':1,'class_name':'pad','source_asset':'root0/landing-base.png','source_content_hash':'h0'}]}],'inspection'),
    ]
    for name,classes,samples,pattern in bad_specs:
        bad=_write_pad_reference_pool(tmp_path/name,classes,samples)
        with pytest.raises(ValueError,match=pattern):
            reference_scenes(bad)


def test_prepare_derives_pad_classes_from_artwork_and_avoids_aliasing(tmp_path):
    from dataset_generator_m1 import blender_pilot as pilot

    inputs=_write_pilot_inputs(tmp_path/'inputs',reverse_artwork=True)
    canonical=_write_pad_reference_pool(tmp_path/'canon-pool',['landing_base','takeoff_base'],[
        {'annotations':[
            {'class_id':1,'class_name':'takeoff_base','source_asset':'root0/takeoff-base.png','source_content_hash':inputs['takeoff_sha']},
            {'class_id':0,'class_name':'landing_base','source_asset':'root0/landing-base.png','source_content_hash':inputs['landing_sha']},
        ]},
    ])
    historical=_write_pad_reference_pool(tmp_path/'hist-pool',['pad'],[
        {'annotations':[
            {'class_id':0,'class_name':'pad','source_asset':'root0/takeoff-base.png','source_content_hash':inputs['takeoff_sha']},
            {'class_id':0,'class_name':'pad','source_asset':'root0/landing-base.png','source_content_hash':inputs['landing_sha']},
        ]},
    ])

    cfg={
        'reference_pool':str(canonical),
        'artwork':inputs['artwork'],
        'grounds':inputs['grounds'],
        'environments':inputs['environments'],
        'scenes':1,
        'quality_treatments':[],
        'treatments':[{'id':'base'}],
    }
    cfg_path=tmp_path/'config.json';cfg_path.write_text(json.dumps(cfg))
    study_canon=pilot.prepare(cfg_path,tmp_path/'study-canon')
    assert study_canon['contract']['categories']==[{'id':0,'name':'landing_base'},{'id':1,'name':'takeoff_base'}]
    assert [(a['category_id'],a['class_name']) for a in study_canon['artwork']]==[(1,'takeoff_base'),(0,'landing_base')]

    ordinary=[j for j in study_canon['jobs'] if j['case']=='ordinary']
    overlap=next(j for j in study_canon['jobs'] if j['case']=='overlap')
    assert [(o['category_id'],o['class_name'],o['artwork_index']) for o in ordinary[0]['scene']['objects']]==[
        (1,'takeoff_base',0),
        (0,'landing_base',1),
    ]
    assert [(o['category_id'],o['class_name'],o['artwork_index']) for o in overlap['scene']['objects']]==[
        (1,'takeoff_base',0),
        (1,'takeoff_base',0),
    ]

    cfg_hist={**cfg,'reference_pool':str(historical)}
    cfg_hist_path=tmp_path/'config-hist.json';cfg_hist_path.write_text(json.dumps(cfg_hist))
    study_hist=pilot.prepare(cfg_hist_path,tmp_path/'study-hist')
    assert study_hist['identity']!=study_canon['identity']
    assert [(a['category_id'],a['class_name']) for a in study_hist['artwork']]==[(1,'takeoff_base'),(0,'landing_base')]
    with pytest.raises(ValueError,match='different configuration/source identity'):
        pilot.prepare(cfg_path,tmp_path/'study-hist')

    # Relocated portable bundles rename artwork files and rely on validated reference hashes.
    bundle_dir=tmp_path/'bundle';bundle_dir.mkdir()
    (bundle_dir/'artwork-0.png').write_bytes(inputs['takeoff'].read_bytes())
    (bundle_dir/'artwork-1.png').write_bytes(inputs['landing'].read_bytes())
    cfg_bundle={**cfg,'artwork':[str(bundle_dir/'artwork-0.png'),str(bundle_dir/'artwork-1.png')],'input_bundle_identity':'a'*64}
    cfg_bundle_path=tmp_path/'config-bundle.json';cfg_bundle_path.write_text(json.dumps(cfg_bundle))
    study_bundle=pilot.prepare(cfg_bundle_path,tmp_path/'study-bundle')
    assert [(a['category_id'],a['class_name']) for a in study_bundle['artwork']]==[(1,'takeoff_base'),(0,'landing_base')]

    # Reject unknown artwork names, duplicate classes, duplicate content hashes, and reference/file conflicts.
    bad_name=tmp_path/'custom.png';bad_name.write_bytes(inputs['landing'].read_bytes())
    (tmp_path/'bad-name.json').write_text(json.dumps({**cfg,'artwork':[str(bad_name),str(inputs['takeoff'])]}))
    with pytest.raises(ValueError,match='landing-base.png or takeoff-base.png'):
        pilot.prepare(tmp_path/'bad-name.json',tmp_path/'out-bad-name')

    dup_dir=tmp_path/'dup';dup_dir.mkdir()
    dup_landing=dup_dir/'landing-base.png';Image.fromarray(np.full((10,10,3),200,np.uint8)).save(dup_landing)
    (tmp_path/'dup-class.json').write_text(json.dumps({**cfg,'artwork':[str(inputs['landing']),str(dup_landing)]}))
    with pytest.raises(ValueError,match='duplicate a pad class'):
        pilot.prepare(tmp_path/'dup-class.json',tmp_path/'out-dup-class')

    same_takeoff=dup_dir/'takeoff-base.png';same_takeoff.write_bytes(inputs['landing'].read_bytes())
    (tmp_path/'dup-hash.json').write_text(json.dumps({**cfg,'artwork':[str(inputs['landing']),str(same_takeoff)]}))
    with pytest.raises(ValueError,match='disagrees with reference class'):
        pilot.prepare(tmp_path/'dup-hash.json',tmp_path/'out-dup-hash')

    dup_bundle=dup_dir/'artwork-1.png';dup_bundle.write_bytes(inputs['takeoff'].read_bytes())
    (tmp_path/'dup-bundle-hash.json').write_text(json.dumps({
        **cfg,'artwork':[str(bundle_dir/'artwork-0.png'),str(dup_bundle)],'input_bundle_identity':'a'*64,
    }))
    with pytest.raises(ValueError,match='distinct content hashes'):
        pilot.prepare(tmp_path/'dup-bundle-hash.json',tmp_path/'out-dup-bundle-hash')

    swapped_pool=_write_pad_reference_pool(tmp_path/'swapped-pool',['landing_base','takeoff_base'],[
        {'annotations':[
            {'class_id':0,'class_name':'landing_base','source_asset':'root0/landing-base.png','source_content_hash':inputs['takeoff_sha']},
        ]},
    ])
    (tmp_path/'mismatch.json').write_text(json.dumps({**cfg,'reference_pool':str(swapped_pool)}))
    with pytest.raises(ValueError,match='disagrees with reference class'):
        pilot.prepare(tmp_path/'mismatch.json',tmp_path/'out-mismatch')


def test_two_class_coco_diagnostic_eval_and_yolo_export(tmp_path):
    from dataset_generator_m1 import blender_pilot as pilot

    inputs=_write_pilot_inputs(tmp_path/'inputs',reverse_artwork=True)
    pool=_write_pad_reference_pool(tmp_path/'pool',['landing_base','takeoff_base'],[
        {'annotations':[
            {'class_id':1,'class_name':'takeoff_base','source_asset':'root0/takeoff-base.png','source_content_hash':inputs['takeoff_sha']},
            {'class_id':0,'class_name':'landing_base','source_asset':'root0/landing-base.png','source_content_hash':inputs['landing_sha']},
            {'class_id':0,'class_name':'landing_base','source_asset':'root0/landing-base.png','source_content_hash':inputs['landing_sha']},
        ]},
        {'annotations':[
            {'class_id':0,'class_name':'landing_base','source_asset':'root0/landing-base.png','source_content_hash':inputs['landing_sha']},
            {'class_id':1,'class_name':'takeoff_base','source_asset':'root0/takeoff-base.png','source_content_hash':inputs['takeoff_sha']},
        ]},
    ])
    cfg={
        'reference_pool':str(pool),
        'artwork':inputs['artwork'],
        'grounds':inputs['grounds'],
        'environments':inputs['environments'],
        'scenes':2,
        'quality_treatments':[],
        'treatments':[{'id':'base'}],
    }
    cfg_path=tmp_path/'config.json';cfg_path.write_text(json.dumps(cfg))
    study_dir=tmp_path/'study'
    study=pilot.prepare(cfg_path,study_dir)

    job0=next(j for j in study['jobs'] if j['id']=='000-base-fast')
    job1=next(j for j in study['jobs'] if j['id']=='001-base-fast')
    overlap=next(j for j in study['jobs'] if j['id']=='diagnostic-overlap')

    # Scene 0 drops middle instance (orig idx 1), retaining orig indices [0 (takeoff=1), 2 (landing=0)].
    m0=np.zeros((2,32,48),bool);m0[0,2:10,4:14]=True;m0[1,14:24,20:32]=True
    _commit_scene_output(study_dir,study,job0,m0,m0,retained_original_indices=[0,2])

    # Scene 1 fully hides instance 0 (landing=0), leaving instance 1 (takeoff=1) visible.
    f1=np.zeros((2,32,48),bool);f1[0,2:10,4:14]=True;f1[1,14:24,20:32]=True
    v1=f1.copy();v1[0]=False
    _commit_scene_output(study_dir,study,job1,v1,f1,retained_original_indices=[0,1])

    # Overlap diagnostic keeps two identical stacked instances from scene 0's first object (takeoff=1).
    mo=np.zeros((2,32,48),bool);mo[0,4:12,6:18]=True;mo[1,4:12,12:24]=True
    _commit_scene_output(study_dir,study,overlap,mo,mo,retained_original_indices=[0,1])

    summary=pilot.export_study(study_dir,yolo=True)
    assert summary['images']==2 and summary['instances']==3
    assert all(summary['yolo'][t]['status']=='complete' for t in ('detection','segmentation'))

    expected_categories=[{'id':0,'name':'landing_base'},{'id':1,'name':'takeoff_base'}]
    for semantics in ('visible','full'):
        coco=json.loads((study_dir/f'coco-{semantics}.json').read_text())
        assert coco['categories']==expected_categories
        assert [(a['category_id'],a['instance_id'],a['original_instance_id']) for a in coco['annotations']]==[
            (1,0,0),(0,1,2),(1,1,1),
        ]
        diag=json.loads((study_dir/f'diagnostic-overlap-coco-{semantics}.json').read_text())
        assert diag['categories']==expected_categories
        assert [(a['category_id'],a['instance_id'],a['original_instance_id']) for a in diag['annotations']]==[
            (1,0,0),(1,1,1),
        ]
        prepared=prepare_dataset(study_dir/f'evaluation-{semantics}.json',tmp_path/f'prepared-{semantics}')
        assert prepared['support']=={'0':1,'1':2}

    import yaml
    coco_visible=json.loads((study_dir/'coco-visible.json').read_text())
    image_ids=[row['id'] for row in coco_visible['images']]
    assert len(image_ids)==2
    for task in ('detection','segmentation'):
        data_yaml=yaml.safe_load((study_dir/f'yolo-{task}'/'data.yaml').read_text())
        assert data_yaml['names']=={0:'landing_base',1:'takeoff_base'}
        labels1=(study_dir/f'yolo-{task}'/f'labels/{image_ids[0]}.txt').read_text().splitlines()
        labels2=(study_dir/f'yolo-{task}'/f'labels/{image_ids[1]}.txt').read_text().splitlines()
        assert [line.split()[0] for line in labels1]==['1','0']
        assert [line.split()[0] for line in labels2]==['1']


def test_only_stacked_diagnostic_exports_canonical_two_class_without_ordinary(tmp_path):
    from dataset_generator_m1 import blender_pilot as pilot

    inputs=_write_pilot_inputs(tmp_path/'inputs')
    pool=_write_pad_reference_pool(tmp_path/'pool',['landing_base','takeoff_base'],[
        {'annotations':[
            {'class_id':0,'class_name':'landing_base','source_asset':'root0/landing-base.png','source_content_hash':inputs['landing_sha']},
        ]},
    ])
    cfg={
        'reference_pool':str(pool),
        'artwork':inputs['artwork'],
        'grounds':inputs['grounds'],
        'environments':inputs['environments'],
        'scenes':1,'quality_treatments':[],'treatments':[{'id':'base'}],
    }
    cfg_path=tmp_path/'config.json';cfg_path.write_text(json.dumps(cfg))
    study_dir=tmp_path/'study'
    study=pilot.prepare(cfg_path,study_dir)
    overlap=next(j for j in study['jobs'] if j['case']=='overlap')
    mo=np.zeros((2,32,48),bool);mo[0,4:12,6:18]=True;mo[1,4:12,12:24]=True
    _commit_scene_output(study_dir,study,overlap,mo,mo,retained_original_indices=[0,1])

    result=pilot.export_study(study_dir,yolo=True)
    assert result['images']==0 and result['diagnostic_images']==1
    assert result['yolo']['status']=='unavailable'
    assert not (study_dir/'coco-visible.json').exists()
    diag=json.loads((study_dir/'diagnostic-overlap-coco-visible.json').read_text())
    assert diag['categories']==[{'id':0,'name':'landing_base'},{'id':1,'name':'takeoff_base'}]
    assert [a['category_id'] for a in diag['annotations']]==[0,0]


def test_annotation_rows_and_export_reject_invalid_or_inconsistent_categories(tmp_path):
    masks=np.zeros((2,20,20),bool);masks[0,2:8,2:8]=True;masks[1,10:16,10:16]=True
    with pytest.raises(ValueError,match='Category identity count'):
        annotation_rows(masks,masks,1,category_ids=[0])
    for bad in ([2,0],[True,0],[-1,0]):
        with pytest.raises(ValueError,match='Unknown pad category_id'):
            annotation_rows(masks,masks,1,category_ids=bad)
    hidden=masks.copy();hidden[0]=False
    with pytest.raises(ValueError,match='Unknown pad category_id'):
        annotation_rows(hidden,masks,1,category_ids=[99,0])

    # Mixed legacy/canonical study metadata must fail explicitly instead of silently aliasing.
    root=tmp_path/'mixed';scene=fake_study(root)
    study=json.loads((root/'study.json').read_text())
    study['jobs'][0]['scene']['objects']=[{'category_id':0,'class_name':'landing_base'}]
    study['contract']['jobs_sha256']=digest(study['jobs']);study['identity']=digest(study['contract'])
    row=json.loads((scene/'result.json').read_text());row['identity']=study['identity'];row['job']=study['jobs'][0]
    (scene/'result.json').write_text(json.dumps(row));(root/'study.json').write_text(json.dumps(study))
    with pytest.raises(ValueError,match='without declared contract categories'):
        export_coco(root)

    # Canonical study with mismatched artwork/object class or invalid retained index must fail.
    canon=tmp_path/'canon';scene_c=fake_study(canon)
    study_c=json.loads((canon/'study.json').read_text())
    study_c['artwork']=[{'path':'landing-base.png','sha256':'sha0','aspect':1.0,'category_id':0,'class_name':'landing_base'}]
    study_c['jobs'][0]['scene']['objects']=[{'category_id':0,'class_name':'landing_base','artwork_index':0,'source_sha256':'sha0'}]
    study_c['contract']['categories']=[{'id':0,'name':'landing_base'},{'id':1,'name':'takeoff_base'}]
    study_c['contract']['jobs_sha256']=digest(study_c['jobs'])
    study_c['contract']['runtime_sha256']=digest({k:study_c[k] for k in ('config','artwork','grounds','environments')})
    study_c['identity']=digest(study_c['contract'])
    row_c=json.loads((scene_c/'result.json').read_text());row_c['identity']=study_c['identity'];row_c['job']=study_c['jobs'][0]
    row_c['placement_diagnostics']={'retained_original_indices':[1]}
    (scene_c/'result.json').write_text(json.dumps(row_c));(canon/'study.json').write_text(json.dumps(study_c))
    with pytest.raises(ValueError,match='Invalid retained object index'):
        export_coco(canon)

    row_c['placement_diagnostics']={'retained_original_indices':[0]}
    (scene_c/'result.json').write_text(json.dumps(row_c))
    study_c['jobs'][0]['scene']['objects'][0]['class_name']='takeoff_base'
    study_c['contract']['jobs_sha256']=digest(study_c['jobs']);study_c['identity']=digest(study_c['contract'])
    row_c['identity']=study_c['identity'];row_c['job']=study_c['jobs'][0]
    (scene_c/'result.json').write_text(json.dumps(row_c));(canon/'study.json').write_text(json.dumps(study_c))
    with pytest.raises(ValueError,match='canonical class identity'):
        export_coco(canon)

    study_c['contract']['categories']=[{'id':0,'name':'takeoff_base'},{'id':1,'name':'landing_base'}]
    study_c['identity']=digest(study_c['contract'])
    row_c['identity']=study_c['identity'];(scene_c/'result.json').write_text(json.dumps(row_c));(canon/'study.json').write_text(json.dumps(study_c))
    with pytest.raises(ValueError,match='Unsupported study pad categories'):
        export_coco(canon)
