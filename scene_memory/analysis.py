"""Deterministic count-event analysis. No VLM, action inference, or network calls."""

def analyze(snapshot):
 live=snapshot['status']=='live'
 counts=snapshot['observed_counts'];events=snapshot['events']
 inside=[e for e in events if not e.get('from_before_window')]
 increases=sum(e['delta']>0 for e in inside);decreases=sum(e['delta']<0 for e in inside)
 span=round(snapshot['observed_span_s'],2)
 if not counts:
  text='暂无有效检测采样，无法确认人数或变化。'
 else:
  text=f"已记录最近{span:g}秒的{snapshot['sample_count']}个有效采样点，人数范围{counts['min']}至{counts['max']}人。"
  text+=f"当前检测为{snapshot['current_count']}人。" if live else '当前来源不可用，不能把历史人数当作现在的人数。'
  if inside:text+=f'观测到人数上升{increases}次、下降{decreases}次；这不等同于确认人员进出。'
  else:text+='窗口内没有可确认的人数变化事件；不能排除采样间隔内的变化。'
  if snapshot['sampling_gaps']:text+='期间存在采样缺口，不跨缺口推断变化。'
  if not snapshot['full_window_observed']:text+='记录未严格覆盖完整10秒。'
 return {'current_count':snapshot['current_count'] if live else None,'summary':text,
  'increase_observations':increases,'decrease_observations':decreases,
  'events':events,'scope':'仅检测人数元数据，不识别具体动作或桌面物品',
  'cloud_vlm_enabled':False,'image_egress':False}
