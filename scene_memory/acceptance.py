"""Evidence-only summary. Missing labels/hardware tests remain NOT TESTED."""
import argparse
import json
from pathlib import Path
import statistics


def measure(data):
    rows=[x for x in data['samples'] if 'status' in x]
    if len(rows)<2:raise ValueError('insufficient measurement samples')
    first,last=rows[0],rows[-1];duration=last['monotonic']-first['monotonic']
    count=last['status']['frames']-first['status']['frames']
    def rss(status):
        return next((int(line.split()[1]) for line in status.splitlines() if line.startswith('VmRSS:')),0)
    trees=[x.get('process_tree',{}) for x in rows]
    cpu=None
    # /proc stat comm can contain spaces. Fields after final ')' start at field 3.
    if trees[0] and trees[-1] and set(trees[0])==set(trees[-1]):
        def ticks(tree):
            return sum(sum(int(v['stat'].rsplit(')',1)[1].split()[i]) for i in (11,12)) for v in tree.values())
        # RDK Linux USER_HZ is measured in the audit rather than guessed.
        hz=data.get('clock_ticks',100)
        cpu=100*(ticks(trees[-1])-ticks(trees[0]))/hz/duration
    return dict(samples=len(rows),elapsed_s=duration,processed_frames=count,fps=count/duration,
        bpu_ms_mean=statistics.mean(x['status']['bpu_ms'] for x in rows),
        bpu_ms_sample_max=max(x['status']['bpu_ms'] for x in rows),
        processing_ms_mean=statistics.mean(x['status']['processing_ms'] for x in rows),
        main_rss_kib_mean=statistics.mean(rss(x['process_status']) for x in rows),
        process_tree_rss_kib_mean=statistics.mean(sum(rss(v['status']) for v in tree.values()) for tree in trees) if all(trees) else None,
        process_tree_cpu_percent_one_core=cpu,
        models=sorted(set(x['status']['model'] for x in rows)),
        source_errors=sum(bool(x['status'].get('error')) for x in rows),
        ack_samples_online=sum(bool(x['status']['wireless']['esp_online']) for x in rows),
        total_samples=len(data['samples']),sampling_errors=len(data['samples'])-len(rows))


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--directory',type=Path,required=True)
    a=p.parse_args();root=a.directory
    base=json.loads((root/'baseline-final.json').read_text())
    added=json.loads((root/'with-memory-final.json').read_text())
    demo=json.loads((root/'rdk-demo.json').read_text())
    x,y=measure(base),measure(added);ratio=y['fps']/x['fps']
    same=base['source_sha256']==added['source_sha256'] and base['models']==added['models'] and x['models']==y['models'] and base['boot_id']==added['boot_id']
    traced=sum(bool(e['evidence']) and all(o['valid'] for o in e['evidence']) for e in demo['events'])
    result=dict(baseline=x,with_memory=y,fps_retention=ratio,source_unchanged=same,
        fps_short_window_status='PASS' if same and ratio>=.9 else 'FAIL',
        evidence_events=traced,total_events=len(demo['events']),
        persistence=dict(before=demo['observations_before'],after=demo['observations_after'],lost=len(demo['lost_observation_ids']),lost_events=len(demo['lost_event_ids']),
            status='PASS' if not demo['lost_observation_ids'] and not demo['lost_event_ids'] else 'FAIL'),
        integrity=demo['integrity'],backup_integrity=demo['backup_integrity'],
        event_precision=dict(status='NOT TESTED',tp=None,fp=None,fn=None,reason='用户本轮暂不录制；无独立视频标注'),
        event_recall=dict(status='NOT TESTED',value=None),event_time_error=dict(status='NOT TESTED'),
        real_board_reboot=dict(status='NOT TESTED',reason='只重启记忆进程，未重启板卡'),
        offline_hardware=dict(status='NOT TESTED',reason='未修改或断开设备网络'),
        physical_screen=dict(status='NOT TESTED',reason='仅采集ACK，未请求用户屏幕确认'),
        original_start_stop=dict(status='NOT TESTED',reason='未中断现有检测服务'),
        overall='PARTIAL',scope='短时元数据闭环已实测；实景事件精度、真实录像、全量硬件回归未验收')
    (root/'acceptance.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps(result,ensure_ascii=False,indent=2))

if __name__=='__main__':main()
