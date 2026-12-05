"""Synthetic SQLite storage workload only, not behavior accuracy validation."""
import json
from pathlib import Path
import sys
import tempfile

HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE.parent))
from episodic import Store
from cafe.storage import Ledger
from cafe.engine import RULE_VERSION


def run(n=1000):
    with tempfile.TemporaryDirectory() as temp:
        store=Store(Path(temp)/'storage-workload.sqlite3');ledger=Ledger(store)
        def logical():return store.db.execute('PRAGMA page_count').fetchone()[0]*store.db.execute('PRAGMA page_size').fetchone()[0]
        initial=logical()
        for i in range(n):
            evidence=[dict(ts=1700000000+i*10+j,mono=100+i*10+j,frame_ref=str(i)+'-'+str(j),session='storage-workload-not-real-video',
                xy=[100+j*100,440],bbox=[80+j*100,40,120+j*100,440],kind='person',model_version='storage-fixture',
                source='synthetic_storage_only',detector_score=None,detector_confidence_available=False,
                head_proxy=[100,80],wrists=[[100,100],[140,300]],object=dict(name='cup',score=.7,bbox=[80,80,110,110],frame_ref='obj'+str(i)+str(j),ts=1700000000+i*10+j),strict_same_frame=False) for j in range(4)]
            ledger.put(dict(type='drink_candidate',start=evidence[0]['ts'],end=evidence[-1]['ts'],confirmed=evidence[-1]['ts'],
                track_ref='fixture-'+str(i),certainty='action_candidate',confidence=None,rule_version=RULE_VERSION,rule_sha256='storage-workload',
                physical_action_confirmed=False,evidence=evidence,metadata=dict(meaning='storage test only')))
        growth=logical()-initial;per=growth/n
        out=dict(workload='SYNTHETIC_STORAGE_ONLY; not a real event dataset',events=n,evidence_rows=n*4,
            logical_growth_bytes=growth,bytes_per_event_measured=per,
            scenarios=[dict(events_per_day=k,day_bytes=per*k,month_30d_bytes=per*k*30) for k in (100,1000,5000)],
            pose_sampling=[dict(hz=hz,pose_samples_per_day=hz*86400,continuous_pose_bytes_per_day=0,
                event_growth_basis='same event count and max 4 evidence snapshots; detection frequency affects recall, not per-frame persistence') for hz in (1,2,4,8)],
            excludes='V1 ongoing observations, SQLite WAL transient writes, backups, original detection logs; no video',integrity=store.integrity())
        store.close();return out

if __name__=='__main__':print(json.dumps(run(),ensure_ascii=False,indent=2))
