# DGC4 双向学习控制

V3 原人数 JSON/HMAC、ESP37865 / RDK37866 及 DGP3 body17+palms2 完全保留。完整 body17+hand21+hand21 只在RDK学习，不扩展实时骨骼包。

控制独立使用 ESP UDP37867 → RDK UDP37868。服务必须从原 `/status.wireless` 读取最近已验证的 ESP IP、会话、ACK年龄；只接受同一 IP/固定端口、同一32 hex会话且 ACK age<3s。ESP只接受原人数owner IP/37868及本地有效session/lease。镜像和屏幕旋转不发命令。

## 字节格式

全部数字小端。头40B + UTF-8 JSON + HMAC-SHA256 32B，整包≤1200B。

- 0–3：ASCII `DGC4`
- 4：version=4
- 5：kind=1 request，2 reply；3预留state，当前ESP只收2
- 6–7：payload字节数u16
- 8–23：原人数session的16字节（32hex解码，不是ASCII字符）
- 24–39：request_id 16随机字节，同一操作重试必须不变
- 40起：紧凑JSON，HMAC计算收到的实际头+payload字节，不要求键顺序
- 尾32B：使用原32字节配对key的HMAC，恒定时间比较

JSON禁非有限值、重复字段；消息长度/版本/源/租约不符直接丢弃，不回包暴露信息。

请求：`{"op":"identity.name","args":{"track_id":11,"name":"Alan"}}`

回执：`{"ok":true,"status":"enrolled","result":{"profile_id":1,"name":"Alan","status":"enrolled"}}`

支持 identity.name(track_id,name)、identity.reject(track_id)、identity.rename(profile_id,name)、identity.delete(profile_id)、action.start(label)、action.stop、action.reject、action.invalidate(sample_id)、action.rollback(version)、state.get(offset)。姓名/标签 `0` 等价对应reject。ESP输入0直接发纠错；场景学习无需选人。

`state.get`返回四人一页、next_offset(0/4/…/60)、当前动作、学习状态、source_fresh及故障。最多64个可显示人名轮换，ESP750ms查询一页，18秒名称缓存。命名profile_id为SQLite integer；ESP按u32处理，候选档案数量远低于此界限。身份未知使用#track_id，状态过期不得永久显示旧姓名。

ESP单pending，首发+最多三次700ms重发；用户操作优先于只读查询。超时显示未完成，不宣称命名/学会成功；后续查询可核对结果。请求不会进入姿态队列。RDK分别使用有界接收/回应队列、限流与独立网络线程。

## 幂等和数据

`control_requests(session,id)`保存规范请求摘要和完整回执。重发返回同一回执，不重复创建档案/样本；同ID不同内容返回request_id_conflict。ledger与修改在同一SQLite SAVEPOINT事务中；进程重启后仍生效，保存七天/4096条。随机ID与会话一起限定重放范围。state.get为只读，实时分页不写ledger。

`ok=true`表示命令被处理，**不等于学会**：needs_more_samples还需示教，rejected_quality/rejected_resource_limit不收样本，ready只表示最低样本条件满足。confidence是相似度派生分数，非经校准的人类身份/行为概率。baseline_rule来自V3规则；recognized才是学习库匹配。

SQLite独立库使用 profiles / appearances / identity_feedback / action_samples / action_versions / version_samples / action_feedback / settings / control_requests。SQL导出见 `rdk/schema.sql`。WAL、外键、参数化SQL、嵌套SAVEPOINT；原场景记忆库不迁移、不加列。动作版本回滚创建新快照，保留原样本与负反馈。

原key、SSH与网络配置不变。默认影子模式不加载key、不绑定控制端口、不向ESP发送数据。未经用户批准不激活sidecar或刷写固件。

## V4.6 可靠控制修订（DGC4 字节头、HMAC、端口不变）

以下取代上文“用户请求2.8秒后丢弃”和同步执行的描述。V4.5 历史 `control_requests` 保留，不覆盖、不删除。V4.6 新业务使用 `reliable_jobs`；旧版固件/新服务混用时身份写入因缺少 target 被安全拒绝，因此应配套部署、配套回滚。

1. ESP 用户点击保存/开始/结束/纠错后生成随机128位 request_id，先将**这一个用户请求**写入 ESP NVS `pose_control/pending`，保存失败不发送。只读 state 轮询、拼音编辑、镜像和旋转不写该 NVS、不产生业务命令。
2. RDK 控制网络线程验证原认证租约、HMAC后直接持久受理，返回 `{"ok":true,"status":"accepted","final":false,"result":{}}`。这表示请求登记提交，不表示人物档案或动作样本已保存；网络线程不执行 OSNet/DTW，重试不进入视觉 FIFO。
3. 原异步视觉 worker 从数据库读取唯一待处理请求；尚未获得足够新鲜且合格的多帧外观时返回 `collecting_features,final:false`，最多60秒后给出明确失败原因。ESP 此时显示“特征采集中”。姓名输入不再受24词字库白名单限制：合法UTF-8、非控制字符、姓名1–12字、动作1–16字。
4. ESP 收到受理后以同一业务ID查询：`{"op":"request.get","args":{"request_id":"32位hex"}}`。查询本身不新增业务记录。业务变更与最终结果在**同一个 SQLite 事务**提交；最终 `final:true` 才能显示“已保存”，`ok:false` 展示 `result.reason` 的真实原因，不能把所有 `rejected` 都解释成“纠错已保存”。
5. 受理或最终ACK丢失时，ESP继续同ID重试/查询；切换原无线会话时只更新头部session和HMAC，业务ID不变。ESP重启从NVS恢复pending。与原版不同，2.8秒只是短重试阶段，之后降频等待确认，不丢弃业务ID。离线显示等待恢复，不能把网络超时显示为“数据库未保存”。
6. RDK重启后保留最终结果；尚未完成的、绑定旧运行时场景的请求改为持久终态 `interrupted`，**不**对新场景自动重新执行；ESP核对后可发起新操作。已开始但未结束的录制不会被伪称已保存，当前学习状态以 `state.get.learning` 为准。

`reliable_jobs` 主键为全局 request_id，不受DGP3会话更新影响；同ID不同规范payload返回 `request_id_conflict`。最多16个待处理、16384条总账本；账本满拒绝新增、不自动删除旧ID后重新执行。恢复历史数据库时必须使用配套备份/版本操作，数据库恢复前已提交但备份中不存在的请求会查询到 `not_found`，显示需核对，不重新建档。

`state.get.people[]` 新增 `target`：每次当前人物出现的64位随机观察代际令牌。`identity.name/reject` 必须同时携带 `track_id` 和对应 `target`。人物消失、同编号重新出现、原生产源实例变化或连续观察断开超过1.5秒，令牌更新且丢弃该轨旧外观缓存。受理与执行都校验代际，防止输入姓名过程中 #ID 被另一个人复用。该令牌只负责跟踪绑定，**不代表真实身份**；真正Re-ID仍来自摄像头外观特征和OSNet。

示例：

```json
{"op":"identity.name","args":{"track_id":11,"target":"6f12a7db8e954163","name":"王晓岚"}}
{"ok":true,"status":"collecting_features","final":false,"result":{"observations":2,"required":3}}
{"ok":true,"status":"enrolled","final":true,"result":{"profile_id":3,"name":"王晓岚","saved":true,"identity_accuracy":"unverified"}}
{"ok":false,"status":"rejected","final":true,"result":{"reason":"target_changed; reopen person"}}
```

命名成功仅说明档案事务已提交；动作 `ready/needs_more_samples` 仅说明样本状态。均不等于实景准确率通过。原DGP3、Wi-Fi配置、配对key、原检测/语音服务、网络地址保持原有管理方式。


## V4.6 DGP4 完整手指传输（替换掌心显示）

源为RDK独立姿态线程，6.5Hz目标；与Re-ID/学习worker隔离。默认只影子编码，真实发送须`--enable-pose59 --enable-control --key-file`显式启用。源UDP37869→ESP37865；仍检查原V3租约来源IP、当前session及既有HMAC key，原计数/发现/ACK仍在原通道。

保留48B小端`<4sBBHIQHBB16sHHHH`头、CRC32及HMAC-SHA256：magic DGP4、version4。kind1为body17，每人track_id4+17×6=106B，每页10人；kind2为左右手42，每人4+42×6=256B，每页4人。两流同seq/timestamp，分别原子组帧；最大body页1145B、hand页1109B，均小于1200B。64人最多7+16页。坐标uint16归一化，flags bit0有效、bit1置信已知；UNKNOWN=flags1,c0，missing=flags0，不能把unknown写成已知0分。

body与hands分开计count/source：body至多64，source为可见总数；hands只从明确关联到body手腕的真实21点中取，source为有手的人数，count为本帧实际下发人数。手部预算不足轮转或降0；页面丢失/重复/乱序/过期不得阻塞body。ESP只在body/hand同seq且600ms内绘手；缺手不重用别人的旧手。hand缓存和pending合计32768B在PSRAM，失败继续人体并明确手内存不足。

人体DGP4新帧600ms内优先，过期可回退原DGP3，但仅用其17人体点，不再画旧掌心。DGP3与4独立seq域；镜像仅ESP屏幕投影，左右解剖语义/人物ID/行为不变。双手标准五指20边，UNKNOWN淡黄，身体青蓝，头圈红色。

64KB/s观察预算包含原V3累计pose.bytes差量，新body完整帧优先，hands用剩余预算；shadow和真实发送分别计planned_bytes与bytes，不把计划当实际发出。旧发送器在独立进程，无法预测未来突发，external_overruns如实报告并暂停新流。理论满64人同频59点需要约25,123B/帧，6.5Hz约163KB/s，不可能在64KB/s内保持全量同频；实际覆盖和频率须按场景报告。
