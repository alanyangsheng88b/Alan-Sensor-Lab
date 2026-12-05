#!/usr/bin/env python3
"""Build self-contained comparison and searchable inventory from measured data."""
import base64,csv,html,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent.parent
OUT=ROOT/'results/ai-audit'
def esc(x):return html.escape(str(x))
def table(headers,rows):return '<table><thead><tr>'+''.join('<th>'+esc(h)+'</th>' for h in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join('<td>'+str(v)+'</td>' for v in row)+'</tr>' for row in rows)+'</tbody></table>'
def image(p,label):
 if not p.exists():return ''
 return '<figure><img src="data:image/jpeg;base64,'+base64.b64encode(p.read_bytes()).decode()+'"><figcaption>'+esc(label)+'</figcaption></figure>'
def shell(title,body):return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>'''+esc(title)+'''</title><style>body{background:#111920;color:#e7eef2;font:15px system-ui;line-height:1.6;margin:28px}main{max-width:1250px;margin:auto}h1{font-size:26px}h2{font-size:20px;margin-top:32px}a{color:#9ddce1}table{width:100%;border-collapse:collapse;font-size:14px}th,td{padding:10px;border-bottom:1px solid #3e4a53;text-align:left;vertical-align:top;overflow-wrap:anywhere}th{background:#22303b}small,figcaption{color:#b8c7cf}figure{margin:0}img{width:100%;height:auto}section.grid{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:20px}input{padding:12px;width:90%;margin:16px 0}details{margin:16px 0}code{overflow-wrap:anywhere}</style><main><h1>'''+esc(title)+'</h1>'+body+'</main></html>'
def main():
 inv=json.loads((OUT/'inventory.json').read_text());bench=json.loads((OUT/'model-benchmark-final/summary.json').read_text());live=json.loads((OUT/'live/summary.json').read_text()) if (OUT/'live/summary.json').exists() else []
 by={r['model']:r for r in live};names={'yolov5':'YOLOv5s','yolov8':'YOLOv8n','yolov10':'YOLOv10n','yolov8-seg':'YOLOv8n 实例分割','tros-body':'TROS 人体 / 跟踪 / 手势'}
 rows=[];csvrows=[]
 for b in bench:
  n=b['model'];l=by.get(n,{});sample=b.get('samples',{}).get('c100',[])
  effect='、'.join(f"{d['name']} {d['score']:.3f}"+(f" / 掩膜{d['mask_pixels']}像素" if 'mask_pixels' in d else '') for d in sample)
  row=[names[n],b.get('status'),f"{l['received_fps']:.2f}" if 'received_fps'in l else '未测',f"{l['bpu_ms_mean']:.2f}" if 'bpu_ms_mean'in l else '未测',f"{b['processing_fps']:.2f}",f"{b['bpu_ms_mean']:.2f}",effect or '阈值0.4下无检出']
  rows.append([esc(v) for v in row]);csvrows.append(row)
 native=json.loads((ROOT/'results/tros/live/summary.json').read_text());ts=native['topics'];l=by.get('tros-body',{})
 row=[names['tros-body'],'人体/短时ID跟踪 PASS；已知手势待验证',f"{l['received_fps']:.2f}" if 'received_fps'in l else '未测',f"{l['bpu_ms_mean']:.2f}" if 'bpu_ms_mean'in l else '未测','不适用','人体13.43 / 手点2.51 / 手势2.41','人体/头/脸/手/关键点；30帧人体ID=1稳定；手势0=Unknown，不算识别通过']
 rows.append([esc(v) for v in row]);csvrows.append(row)
 headers=['模式','验收','实况输出 FPS','实况 BPU ms','同图计算 FPS','同图 BPU ms','同一 C100 样图结果 / 功能证据']
 with (OUT/'模型性能对比.csv').open('w',newline='',encoding='utf-8-sig') as f:
  w=csv.writer(f);w.writerow(headers);w.writerows(csvrows)
 body='<p>2026-10-19 · RDK X5 8GB · 预装模型 · C100 640×480。<a href="/">返回实时画面</a> · <a href="/inventory">完整资源盘点</a></p>'+table(headers,rows)
 body+='<p><strong>口径：</strong>实况每模式接收20秒，数字是Mac实际收到的MJPEG帧率；TROS主动限输入10 FPS。同图计算为同一C100图片、预热5次后重复60次，含预处理/推理/后处理/画框，不含取流和传输；原YOLOv5服务同时运行，非芯片独占极限。置信度阈值0.4、NMS0.45。无标注精度集，样图分数不可当mAP或跨模型精度排名。</p>'
 body+='<p>TROS实况BPU为当前消息实际执行阶段的时间之和；无有效手部时会跳过后级，因此不等于每帧三个模型完整执行耗时。ROI类型body表示人体，与COCO的person命名不同。TROS多模型BPU耗时按节点时间戳差计算，安装版本的time_ms_duration字段异常，未采用；ROI置信度有零值，原样保留。人体跟踪是IOU2目标ID稳定性测试，未启动机器人运动控制或验证遮挡重识别。手势链路运行与明确识别手势是两个验收项；额外C100竖拇指画面30帧诊断回放仍为Unknown。</p>'
 body+='<h2>检测与实例分割样例：完全相同的输入</h2><section class="grid">'+''.join(image(OUT/f'model-benchmark-final/{b["model"]}-c100.jpg',names[b['model']]) for b in bench)+'</section>'
 body+='<h2>TROS 实况与跟踪</h2><section class="grid">'+image(ROOT/'results/tros/live/body-detected.jpg','人体、头脸、手与关键点 / ID')+image(ROOT/'results/tros/worker-live.jpg','纯感知 TROS 桥接，Unknown 保留为未识别')+'</section>'
 body+='<h2>适用范围与运行边界</h2><p>YOLO模式使用预装pyeasy_dnn及官方后处理协议适配；实例分割输出真实像素掩膜。TROS使用隔离ROS_DOMAIN_ID=87与本机回环输入，不抢占摄像头，未启动底盘/舵机控制节点。没有安装包、下载模型、修改系统服务或网络配置。完整依赖与摄像头限制见资源盘点。</p>'
 body+='<details><summary>实际输出和测试限制</summary><pre>'+esc(json.dumps(live,ensure_ascii=False,indent=2))+'</pre></details>'
 body+='<h2>后处理参考与本机依据</h2><p><a href="https://github.com/D-Robotics/rdk_model_zoo/tree/rdk_x5/samples/vision/ultralytics_yolo">D-Robotics 官方 Model Zoo</a> · <a href="https://github.com/D-Robotics/hand_gesture_detection">官方手势定义</a>。本机实际张量以 logs/ai-audit/model-info.txt 为准：本次YOLOv10为6输出原始检测头，不能套用其他版本3输出成品框解码。</p>'
 if (ROOT/'results/interaction/交互Demo验收.html').exists():body='<p><strong>2026-10-20 手势已修复：</strong><a href="/interaction-report">查看最新人体交互Demo验收</a>。下表保留2026-10-19历史测量。</p>'+body
 (OUT/'模型测试对比.html').write_text(shell('RDK X5 预装 AI 实测对比',body))
 s=inv['summary'];body='<p>只读盘点 /app、/opt/hobot/model、/opt/tros/humble；模型按真实路径去重。'+esc(s)+'。73个模型候选包含非X5和测试模型，不代表73项运行通过。</p><input id="q" placeholder="输入模型、功能、包名或路径进行筛选" oninput="filterRows()">'
 modelrows=[[esc(m['function_family']),esc(m['kind']),esc(m['real_path']),f"{m['bytes']/1024/1024:.2f} MB",'<details><summary>'+str(len(m['paths']))+' 条路径</summary>'+esc('\n'.join(m['paths']))+'</details>'] for m in inv['models']]
 body+='<h2>所有模型候选及非模型文件</h2>'+table(['功能','类型','真实路径','大小','别名'],modelrows)
 body+='<h2>AI 源码入口</h2>'+table(['路径','导入依赖'],[[esc(e['path']),esc(', '.join(e.get('imports',[])))] for e in inv['ai_source_examples']])
 body+='<h2>TROS 包、依赖及启动入口</h2>'+table(['包','依赖','launch','可执行文件'],[[esc(e['name']),esc(', '.join(e.get('dependencies',[]))),esc('\n'.join(e.get('launch_files',[]))),esc('\n'.join(e.get('executables',[])))] for e in inv['tros_packages']])
 body+='<p>摄像头适配以源码和实测报告为准：USB图像可喂普通单目视觉算法；MIPI管线不能原样使用C100；双目/深度、IMU、音频和文本编码有额外输入条件。配置、完整路径和证据已保存在 inventory.json 与项目docs。</p><script>function filterRows(){let q=document.getElementById("q").value.toLowerCase();document.querySelectorAll("tbody tr").forEach(r=>r.hidden=!r.textContent.toLowerCase().includes(q));}</script>'
 (OUT/'完整资源盘点.html').write_text(shell('RDK X5 已安装 AI 资源',body))
 print('comparison HTML, inventory HTML, CSV ready')
if __name__=='__main__':main()
