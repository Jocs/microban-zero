# 控制、训练和中控台的代码边界

[返回首页](../README.md) · [中控操作](console.md) · [训练流程](lab.md)

## 从一次请求找到负责的代码

| 要改的行为 | 入口及边界 | 主要回归测试 |
| --- | --- | --- |
| 从步态输出计算关节角 | [policy.py](../src/mb/policy.py) 的 `desired_angles` 把 18 维输出转换成请求角，头部由调用者单独给出。`targets` 先校验动作，再对请求角施加位置和速率保护。训练台保留保护前的请求角，以便解释越限。动作跟踪另用 [track_target](../training/lab/physics.py) 计算参考轨迹的残差。 | [控制](../tests/test_control.py) · [物理试跑](../tests/test_lab_physics.py) |
| 重算日志与诊断分页 | [history.py](../src/mb/console/history.py) 读取分页和原始回包，往前多读一帧以识别跨页事件。原始包只预览前 200 个，校验覆盖整页。CLI 与中控都调用 [verify_replay](../src/mb/demo.py)，只在副本上改动第 175 帧的右膝。 | [分页](../tests/test_console_history.py) · [回放](../tests/test_demo.py) |
| 验证导出与验收结论 | [acceptance.py](../src/mb/diagnostics/acceptance.py) 核对模型、向量、分段与测试组合。[standard.py](../training/lab/standard.py) 和 [evidence.py](../src/mb/console/evidence.py) 复用这些判据。目录枚举和影子记录关联留在中控。 | [验收](../tests/test_console.py) · [策略](../tests/test_policy.py) |
| 训练任务与记录列表 | [Lab](../src/mb/console/lab.py) 校验并固定输入、启动工作进程、管理退出与恢复。[lab_catalogue.py](../src/mb/console/lab_catalogue.py) 定义公开摘要和筛选规则。完整证据且模型兼容时，列表才展示策略评估。 | [训练服务](../tests/test_lab_service.py) |
| 新增台架诊断 | [benchAccess.tsx](../web/src/benchAccess.tsx) 的 `taskNodes` 决定前端所需设备和确认内容。[Bench](../src/mb/console/bench.py) 独立核对设备、档案版本和单次许可。新增设备操作时同时检查 `DEVICE_TASKS`、`_nodes` 和执行分支。 | [台架](../tests/test_console_bench.py) · [浏览器](../web/e2e/console.spec.ts) |

## 谁持有任务锁

[Console.call](../src/mb/console/server.py) 先检查会话权限。进程内的 `Console.task` 串行处理台架、标定、演示生成和实时仿真启动请求。跨服务实例的互斥由 [mb.locking](../src/mb/locking.py) 在 `runs/.mb-work.lock` 上执行。检查任务是否空闲时，以文件锁为准。

- 台架与标定请求自行取得文件锁，写完审计记录后释放。实时仿真正在退出时，界面状态可能先变为空闲。
- [实时仿真](../src/mb/console/live.py) 启动成功后由工作线程持有描述符，归档结束后释放。
- 训练启动时把描述符传给子进程，父进程的监视线程在工作进程退出后关闭自己的描述符。暂停训练期间继续持锁。启动失败时由启动方清理。

## 写入和回读

[mb.files](../src/mb/files.py) 提供路径核对、严格 JSON 解析和同目录原子替换。日志保留解析位置，HTTP 和训练请求使用本地化错误。标定档案单独使用[排序、缩进并带末尾换行的编码](../src/mb/console/profiles.py)，这些字节参与版本摘要。调整存储时运行[文件边界测试](../tests/test_file_boundaries.py)，覆盖重复键、非有限数、链接、写入失败和锁释放。
