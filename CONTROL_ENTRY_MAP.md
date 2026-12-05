# 22 个入口映射（Phase A）

全部 .command 已逐项检查；以下为源码映射，并非硬件验收。网关 API 继承现有本地/HTTPS会话、Origin 和固定 SSH 指纹保护。表内“暂锁”指网页 API 拒绝变更，原脚本仍保留。受控启停已编写，未经运行时验收。所有硬件操作均未执行。

| 原入口 (.command) | 现有实现 | 网页/API | 参数与权限 | 状态 |
|---|---|---|---|---|
| 停止咖啡馆行为 | scene_memory/cafe/deploy.py stop | /api/action cafe-stop | 确认 / 独立进程复查 | 已接入，待测试 |
| 停止场景记忆 | scene_memory/remote.py stop | /api/action memory-stop | 确认 / 咖啡馆须停止 | 已接入，待测试 |
| 停止姿态识别 | pose.manage stop --apply | /api/action pose-stop | 共享源保护 | 暂锁；非等价 |
| 停止实时检测 | scripts/launch.py stop | 待设计独立停止 | 共享源保护 | 保留脚本 |
| 切换RDK网络 | tools/network_setup.py | /api/wifi switch/keep/rollback | SSID、密码、优先级、确认 | 原功能复用 |
| 启动咖啡馆行为 | scene_memory/cafe/deploy.py start | /api/action cafe-start | 确认 / 检测、姿态、场景新鲜度 | 已接入，待测试 |
| 启动场景记忆 | scene_memory/remote.py start | /api/action memory-start | 确认 / 检测服务运行 | 已接入，待测试 |
| 启动姿态识别 | pose.manage start --apply | /api/action pose-start | 确认 / CONNECT_SCRIPT 验证现有版本 | 已接入；非旧版切换，待测试 |
| 启动实时检测 | scripts/launch.py start | /api/connect（现有版本） | 原入口可能改模型 | 启动器复用；非等价 |
| 启动控制中心 | control_center/launcher.py | 本机启动器 | 本机 | 复用 |
| 回滚姿态RDK | pose.manage rollback --apply | 待设计受控回滚 | 版本验证/确认 | 保留脚本 |
| 打开实时预览 | scripts/launch.py open | /data/snapshot.jpg /data/raw.jpg | 认证 | 网页预览；不隐式启动 |
| 故障诊断 | tools/diagnose.py | /api/status /api/action logs /api/repair | 认证 | 部分复用；完整报告待接入 |
| 查看语音状态 | voice/status.py | /api/action voice-status | 认证 | 进程状态；非完整等价 |
| 查看运行状态 | scripts/launch.py status | /api/status | 认证 | 原功能部分复用 |
| 查询咖啡馆行为 | scene_memory/cafe/query_recent.py | /api/action cafe-status | 固定最近600秒 | 查询接入 |
| 查询场景记忆 | scene_memory/remote.py run -- ask | 待接入 | 问题文本长度/白名单 | 保留脚本 |
| 检查视觉取帧 | voice/check_vision.py | /data/snapshot.jpg | 认证 | 仅预览；完整取帧验证待接入 |
| 测试10秒场景记忆 | scene_memory/run_on_rdk.py --seconds 16 | 待接入 | 固定时长及资源限制 | 保留脚本；原实际16秒 |
| 登录RDK | scripts/launch.py login | /api/terminal + /terminal | 会话及远端口令 | 原终端复用 |
| 配置设备网络 | tools/network_setup.py | /api/wifi /api/scan /api/handoff | 输入校验与确认 | 原功能复用 |
| 配置语音MCP | voice/configure_endpoint.py | 待接入 | 仅本机私密配置 | 保留脚本 |
