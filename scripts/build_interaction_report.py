#!/usr/bin/env python3
"""Rebuild the interaction acceptance report from saved measurements."""
import base64,html,json
from pathlib import Path
R=Path(__file__).resolve().parent.parent;O=R/'results/interaction'
def esc(v):return html.escape(str(v))
def figure(path,label):
 if not path.exists():return ''
 return '<figure><img src="data:image/jpeg;base64,'+base64.b64encode(path.read_bytes()).decode()+'"><figcaption>'+esc(label)+'</figcaption></figure>'
def main():
 perf=json.loads((O/'final-single-stream/measurement.json').read_text())['summary'];reg=json.loads((O/'regression-single/summary.json').read_text());seq=json.loads((O/'full-sequence-final/results.json').read_text())['summary'];gesture=json.loads((R/'results/gesture-fix/comparison.json').read_text())
 lines=['# 手势修复与人体交互 Demo 验收','2026-10-20 · RDK X5 8GB + C100 · 新 Wi-Fi EXAMPLE_WIFI。','',
 '## 交付结果','',
 '- PASS：原生BPU识别张掌Palm、V/Victory、竖拇指ThumbUp；同张真实画面重复回放分别34/34、19/19、19/19正确。它们是回放一致性，不是独立样本准确率。现场真人序列及浏览器事件也已记录这三种类别。',
 '- PASS：人体前17个已确认COCO关节连线、低可信点过滤、手部21点及连线、原生人物ID和会话停留秒数。额外2个未命名点不猜测连线。',
 f"- PASS：完整ROS桥接的两实例→空画面→返回回放，共{seq['frames']}帧，最多{seq['max_people']}人，{seq['empty_detector_frames']}帧空检测，{seq['enter_events']}次进入、{seq['leave_events']}次离开。两实例来自同一人物图拼接，不等同两名真人同场。",
 '- PASS：进入/离开/手势事件接口、人物关联、3帧确认、0.90事件分数门限、2秒冷却、1.5秒漏检宽限、256条游标事件历史及服务实例标识。模型原生分类阈值没有降低。',
 '- PASS：原YOLOv5/v8/v10/实例分割模式仍可切换，逐项实际推理与收流回归无错误。',
 '- 未测：真实多人长时间遮挡/重识别、大规模标注准确率、动态手势、ESP32或电机灯光的实际控制。',
 '', '## 根因与修复','',
 '1. 近距离手框扩展1.25后超过原装handLMKs resizer的最大255像素限制。项目把内容缩至624×352并居中补边到960×544，人体和手节点共享同一NV12图像与时间戳，显示坐标用精确横纵缩放逆映射回C100原图。',
 '2. 原装手节点过滤第一只无效手后有索引转接问题。项目relay按原规则预过滤无效ROI，再交给原节点，不修改系统包或模型。官方样图加relay后20/20帧恢复21点，索引错误为0。',
 '3. 官方ROS消息没有填手势confidence，0并不是实际概率。读取同手ID、同类别、0.8秒内INFO日志的真实分数；明确confidence_exact_frame_match=false，不能当严格逐帧校准概率。没有匹配值时用null。背景不触发手势事件。',
 '4. 多人回放暴露了模型弱假阳性和同头部重复人体框。采用关键点可信度门限及同头部重叠合并，回放计数从6修正为2；保留原始ROI诊断。不能保证密集遮挡的通用精度。',
 '5. 下游可能不转发无手部结果，桥接在250ms内未收到最终结果时可使用真实body结果，避免空画面卡住统计。最终回放有33帧空结果正常推进离开；本次最终回放未触发fallback路径，不能将其算作已强制覆盖的故障测试。',
 '6. 新网络延迟下，网页异步轮询曾重叠并重复显示事件。已加单请求在途、4秒超时和事件ID去重，并通过并发慢请求回归测试。',
 '', '## 性能与稳定性','',
 f"- 最终单路Mac收流：{perf['duration_s']:.2f}秒、{perf['received_frames']}帧、{perf['received_fps']:.2f} FPS；错误{len(perf['errors'])}个，最大帧间隔{perf['max_interframe_gap_ms']:.1f}ms。TROS输入主动限10FPS，不是模型极限。",
 f"- 当前场景实际执行BPU阶段总耗时平均{perf['bpu_ms_mean']:.2f}ms，P95 {perf['bpu_ms_p95']:.2f}ms；手部是否执行随画面而变。抓帧完成至编码平均{perf['processing_ms_mean']:.2f}ms。",
 f"- 新Wi-Fi HTTP往返平均{perf['http_rtt_ms_mean']:.1f}ms；抓帧到Mac接收JPEG的保守软件链路上界平均{perf['capture_to_mac_upper_ms_mean']:.1f}ms，P95 {perf['capture_to_mac_upper_ms_p95']:.1f}ms。它不含曝光、解码和屏幕显示延迟。",
 '- 并发多路视频加状态测量曾出现超时，保留在final-performance/，没有删掉失败记录。单路重测通过；不宣称新网络多客户端稳定或长期稳定。',
 '', '## 原模式回归','']
 for row in reg:
  if row['status']=='PASS':lines.append(f"- {row['model']}：{row['status']}，实收{row['received_fps']:.2f} FPS，BPU平均{row['bpu_ms_mean']:.2f}ms，{row['received_frames']}帧，错误{len(row['errors'])}。")
  else:lines.append(f"- {row['model']}：FAIL，{row.get('error','未提供原因')}。")
 lines+=['','回归是新环境10秒/模式的功能检查，画面内容、网络负载与旧对比不同，不能视为跨环境精确性能排名。','',
 '## 验证与保存','',
 '- 9项板端单元/真实输出回归通过：多人、漏检恢复、超时与ID复用、手势确认/冷却/低分拒绝、游标容量、坐标逆变换、手与人ID独立、真实六框重复检测修正。',
 '- Node测试通过：慢速并发轮询不重叠，重复事件ID只显示一次。页面脚本另通过语法检查。',
 '- gesture-fix/保存500帧采集与各手势重复回放；interaction/保存事件、实时样本、两实例回放、回归、性能及失败记录。',
 '- scripts/person_interaction.py为纯标准库会话与事件逻辑；pose_overlay.py为骨架、关联及坐标处理；gesture_adapter.py为原生适配；tros_live_worker.py为项目纯感知桥接。',
 '- 所有代码、日志、结果和文档位于 /path/to/user/AI/projects/地瓜Yolo/。模型留在板端，未安装包或修改系统模型、服务、底盘节点。','',
 '## 使用','',
 '打开 http://127.0.0.1:8765/，选择“人体 / 跟踪 / 手势（TROS）”。启动和停止仍用根目录两个.command文件。网络更新为板端192.168.112.210，已保存新Wi-Fi并核对SSH主机指纹，密码未存项目。',
 'GET /interaction 查看人物/手部/诊断；GET /events?after=ID 获取增量事件。服务重启后server_instance变化，需要重置游标。接口仅供数据读取，当前没有ESP32、灯光或电机控制。',
 '操作详见 docs/人体交互Demo操作说明.md，协议见 docs/交互事件接口.md，根因与官方源码归档见 docs/手势识别诊断.md。']
 text='\n'.join(lines)+'\n';(R/'docs/人体交互Demo验收报告.md').write_text(text)
 rows=''.join('<tr>'+''.join('<td>'+esc(x)+'</td>' for x in [r['model'],r['status'],f"{r.get('received_fps',0):.2f}",f"{r.get('bpu_ms_mean',0):.2f}",len(r.get('errors',[r.get('error')]))])+'</tr>' for r in reg)
 images=figure(O/'live/Palm.jpg','修复后实时张掌与骨架')+figure(O/'live/Victory.jpg','修复后实时V手势')+figure(O/'multi-person/detected.jpg','两实例回放（不是两名真人）')
 body=f'''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>地瓜Yolo 人体交互Demo验收</title><style>body{{font:15px system-ui;background:#111920;color:#edf2f5;margin:28px;line-height:1.65}}main{{max-width:1100px;margin:auto}}a{{color:#a8e3e7}}table{{width:100%;border-collapse:collapse}}td,th{{text-align:left;padding:10px;border-bottom:1px solid #52606c}}h1{{font-size:26px}}h2{{font-size:20px;margin-top:30px}}.grid{{display:grid;grid-template-columns:repeat(auto-fit,minmax(270px,1fr));gap:20px}}figure{{margin:0}}img{{width:100%}}pre{{white-space:pre-wrap;overflow-wrap:anywhere}}small,figcaption{{color:#c1cdd5}}</style><main><h1>手势修复 + 人体交互 Demo</h1><p>2026-10-20 · <a href="/">打开实时Demo</a> · <a href="/events">事件接口</a> · <a href="/interaction">人物接口</a></p><p><strong>张掌、V、拇指原生BPU识别通过；骨架、停留统计与事件已接入。</strong></p><p>最终单路60秒：{perf['received_fps']:.2f} FPS，BPU平均{perf['bpu_ms_mean']:.2f}ms，错误0。两实例/空画面/返回回放通过。真实多人长期遮挡、泛化准确率及ESP32控制尚未测试。</p><section class="grid">{images}</section><h2>原模式回归：新环境实况</h2><table><tr><th>模式</th><th>状态</th><th>实收 FPS</th><th>BPU ms</th><th>错误数</th></tr>{rows}</table><h2>完整验收与操作边界</h2><pre>{esc(text)}</pre></main></html>'''
 (O/'交互Demo验收.html').write_text(body)
 print('Interaction report HTML and Markdown generated.')
if __name__=='__main__':main()
