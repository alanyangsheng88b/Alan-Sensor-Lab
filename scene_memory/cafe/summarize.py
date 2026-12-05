"""Build measured V2 acceptance summary without inventing independent labels."""
from collections import Counter
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[2]/'validation/2026-10-26-cafe-v2'
KINDS=['pedestrian_pass','pedestrian_stay','pedestrian_return','vehicle_pass','vehicle_stop','drink_candidate','eat_candidate']


def main():
    def read(n):return json.loads((ROOT/n).read_text())
    probe=read('model-probe.json');track=read('track-profile.json');objects=read('objects-profile.json')
    smoke=read('smoke-v24.json');reg=read('regression.json');notes=read('onsite-feedback.json')
    raw=read('onsite-observation.json');capacity=read('capacity-rdk.json');baseline=probe['baseline']['processed_fps']
    traffic=read('vehicle-rule-correction.json')
    v1=json.loads((ROOT.parent/'2026-10-26-long-term-memory/deployment.json').read_text())
    original=json.loads((ROOT.parent/'2026-10-26-long-term-memory/baseline-final.json').read_text())
    current=read('final-status.json')
    frames=probe['yolov5_concurrent_throughput']
    counts=Counter(e['type'] for e in raw['onsite_window']['events'])
    # This includes V1 ongoing writes; profile was explicitly V2 --dry-run.
    background_per_day=objects['db_logical_growth_bytes']/objects['elapsed_s']*86400
    result=dict(overall='PARTIAL',site_feedback=notes,
        metrics={kind:dict(status='NOT TESTED',tp=None,fp=None,fn=None,precision=None,recall=None,time_error_s=None,
            reason='未记录逐动作时间及完整测试窗口，不能做独立一对一匹配' if kind not in ('eat_candidate','vehicle_pass','vehicle_stop') else '无三明治，或车辆区域遮挡过曝，未取得有效真值') for kind in KINDS},
        onsite_broad_window=dict(start=raw['onsite_window']['range'][0],end=raw['onsite_window']['range'][1],outputs=dict(counts),
            actual_cup_cycles='约3次，用户回忆值，不作精确FN',drink_candidates=counts.get('drink_candidate',0),drink_function_status='FAIL',
            interpretation='窗口输出不是TP计数；该窗口不是独立完整标注测试集'),
        performance=dict(original_tros_includes_pose_fps=baseline,trajectory_only_fps=track['fps'],objects_and_pose_fps=objects['fps'],
            trajectory_fps_retention=track['fps']/baseline,objects_fps_retention=objects['fps']/baseline,
            current_version_smoke_fps=smoke['fps'],current_smoke_frames=smoke['counts']['valid_frames'],current_smoke_errors=smoke['errors'],
            cafe_trajectory_cpu_one_core_percent=track['cpu_percent_one_core'],cafe_object_cpu_one_core_percent=objects['cpu_percent_one_core'],
            trajectory_peak_rss_kib=track['max_rss_kib'],objects_peak_rss_kib=objects['max_rss_kib'],
            concurrent_yolov5_throughput_fps=frames['frames']/frames['elapsed_s'],exclusive_yolov5_fps=None,
            extra_pose_model_fps=None,bpu_hardware_utilization=None,
            measurement_scope='different short live windows; existing TROS pose remains on, no extra pose model; YOLO throughput includes concurrent TROS'),
        memory=dict(schema_changes=0,same_v1_database=True,capacity_workload=capacity,
            estimated_v1_background_bytes_per_day=background_per_day,estimated_v1_background_bytes_per_30_days=background_per_day*30,
            capacity_projection_limit='synthetic per-event bytes and 15-second V1 background allocation extrapolation, not measured day/month behavior volume'),
        regression=dict(preservation=reg['preservation'],integrity=reg['integrity'],
            original_yolo_source_unchanged=reg['existing_source_sha256']==original['source_sha256'],
            v1_release_sources_unchanged=all(reg['existing_v1_source_sha256'].get(k)==v for k,v in v1['files'].items()),
            web_200=sum(x.get('http')==200 for x in reg['web'].values()),web_total=len(reg['web']),
            screen_physical='NOT TESTED',original_start_stop='NOT TESTED',
            no_video_files=not reg['video_files']),
        known_failed_rule_corrections=dict(vehicle_stop_retractions=len(traffic),history_preserved=True,
            turnback_start='new version uses recent motion onset, onsite retest NOT TESTED'),
        final=current)
    (ROOT/'acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result['performance'],indent=2));print('metrics:',{k:v['status'] for k,v in result['metrics'].items()})

if __name__=='__main__':main()
