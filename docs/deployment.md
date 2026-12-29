# Microban Zero 板端诊断版

2026-12-30 · [固件调研与待办清单](firmware.md) · [板端部署进度](progress.md#m3-板端部署与整机验收) · [逐机标定](diagnostics.md)

**没有 HAT 也能验证从安装到中控读回的完整流程。** 第一版提供模拟板和 Linux ARM64 诊断包。服务只开放状态查询、BMI088 芯片身份读取和指定 ID 的飞特舵机读取。始终保持 `DISARMED`，不扫描、不写舵机寄存器、不使能运动。包内只有自检网络。整卡镜像、运动策略安装和现场使能留待后续验收。

## 没有 HAT 时怎么试

在仓库根目录完成一次 `make setup`。自动验证使用临时目录，四种场景跑完后会停止临时服务，无需浏览器、SSH 或板卡。

```sh
make board-check
```

结果保存在 `runs/board/checks/<时间>/summary.json`，同目录下的 `board-diagnostics/` 有八份原始记录。`PASS` 表示每项结果与表格相符，包括应当报错的情形。`CAPTURED` 只表示读到了数据。

| 模拟场景 | BMI088 身份 | 舵机反馈 |
|---|---|---|
| `no-hat` 默认缺板 | `FAIL`，两个地址都读不到 | `FAIL`，没有回包 |
| `healthy` 正常回包 | `MATCH` | `CAPTURED`，19 轴乱序回包按请求顺序重组 |
| `wrong-imu` 芯片不符 | `FAIL` | `CAPTURED` |
| `corrupt-bus` 舵机坏包 | `MATCH` | `FAIL` |

要在中控里操作，先启动独立的模拟板，再启动电脑端页面。首次构建页面需要 [Node.js 和 npm](../README.md#打开本地中控台)。

```sh
make board-sim
make console ARGS="--bench --board-sim runs/board/sim"
```

1. 打开终端显示的地址，在「台架与标定」点击「读取板端状态」。核对 `zero-sim`、模拟场景和版本。点击「读取 BMI088」并确认，检查两颗芯片的错误原因。
2. 保持中控开启，在另一终端执行 `make board-sim ARGS="--scenario healthy"`。回到页面点「刷新状态」，再次读 BMI088。输入模拟舵机 ID `15`，点击「读取舵机」。要演练多轴，填 `15,16` 并勾选唯一 ID 和同步读确认。可换用表中其他场景。
3. 在「诊断摘要与原始回包」核对原始数据，点「导出记录」保存 JSON。每次读取需在 60 秒内单独确认，服务重启或参数变化须重新申请。连接失败时状态变为未知，绝不切换到电脑上的串口。
4. 用 Ctrl+C 结束中控。另执行 `make board-stop ARGS="--sim runs/board/sim"` 停止模拟板。目录会保留，下一次 `make board-sim` 默认回到缺板场景。

![模拟缺少 HAT 时，中控仍能读到服务版本和两个 IMU 地址的失败原因](images/board-no-hat.png)

中控将板端记录单独保存到 `runs/board-diagnostics/`。模拟记录带 `simulation=true` 和 `source=synthetic`，不能写入逐机标定。板端自身保存 `state/diagnostics.jsonl`，约 2 MiB 轮转并保留上一份。原有的 IMU 初始化、六面采样和影子长测仍属于[本机台架工具](diagnostics.md)，本版没有将它们开放给远端。

## 构建与升级

部署方式参考 [Rhoban Microban 主线](https://github.com/Rhoban/microban/blob/d0a128d180ecfce69eaaf31b295a0fce31280bfd/Makefile)及 [dev_v2](https://github.com/Rhoban/microban/blob/2bf03de04bb39eb4bc47e3588e11c429c627e93c/Makefile)。在开发机执行 `make board-package`，输出 `runs/board/mb-board-linux-aarch64.tar.gz` 和 SHA-256。首次构建用 curl 下载并校验固定的 CPython 3.12 和 [uv.lock](../uv.lock) 中的依赖，缓存到 `local/board/`。板上无需联网下载软件。包内不含训练环境、MuJoCo、三维网格、前端、模拟设备或逐机数据。此文件供安装器使用，不能直接刷入 TF 卡。

模拟板也可以逐步演练升级。以下示例在独立目录操作。

```sh
make provision ARGS="--sim runs/board/trial --scenario healthy"
make deploy ARGS="--sim runs/board/trial"
make logs ARGS="--sim runs/board/trial"
make board-stop ARGS="--sim runs/board/trial"
```

- `deploy` 默认构建匹配目标的包，也可用 `--package 路径` 指定已构建的可信包。模拟包使用开发机的 Python 和依赖。安装器拒绝混装，核对整包及逐文件摘要。摘要用于检出损坏，不能代替来源认证。
- 每个版本独立放在 `releases/<清单摘要>/`。通过 63 组 ONNX 自检后才停止旧服务并切换 `current`。启动后核对版本、目标和禁用状态。失败则尝试恢复旧服务，原配置和记录留在版本目录以外。安装器保留已解包的版本，包括自检失败的候选。连续升级前检查 TF 卡剩余空间。
- 成功部署过两个不同版本后，执行 `make rollback ARGS="--sim runs/board/trial"` 恢复 `previous`。重复部署同一版本不会制造回退点。可用 `.venv/bin/python -m pytest -q tests/test_board_install.py` 复验中断、磁盘满、启动失败和回退。
- `make logs` 查询服务快照和最近 20 行服务日志。模拟板使用 `state/service.log`，实机读取用户级 journal。需要回包时看诊断记录。

## 到板后验证

已在 [ZERO 3W 裸板](progress.md#2026-12-30-zero-3w-裸板记录)完成首次部署和一次正常重启，确认服务在 SSH 登录前自动运行。真实总线、多次断电冷启动和实机升级回退需单独验收。先在 ZERO 3W 安装候选 Armbian Minimal ARM64，验证内核、Wi-Fi 和 SSH。在两端准备 rsync，板上准备普通用户、系统 Python 3、可用的 systemd 用户会话及会话总线。先核实 SSH 主机密钥，配置可非交互登录的别名。示例中的 `zero-dev` 和 `zero-01` 分别为别名与本机编号。

```sh
make provision ARGS="--host zero-dev --unit zero-01"
make deploy ARGS="--host zero-dev --package runs/board/mb-board-linux-aarch64.tar.gz"
make logs ARGS="--host zero-dev"
make console ARGS="--bench --board zero-dev"
```

1. 首次只核对板型和服务。安装器要求 Linux aarch64 和设备树中的 ZERO 3W，保存平台记录至 `~/.local/share/microban-zero/platform.json`。未指定 `--bus` 和 `--port` 时明确禁用对应读取。板端只监听私有 Unix 套接字，电脑端的 Python 服务通过 SSH 发请求，浏览器只连电脑的回环地址。
2. `provision` 安装并启用用户级 `microban-zero.service`，默认不调用 sudo。只需开机无人登录自启时，可用运行服务的普通账户在板端终端执行 `sudo loginctl enable-linger "$USER"`。确认 `loginctl show-user "$USER" -p Linger` 返回 `Linger=yes`，重启后检查 `systemctl --user status microban-zero.service`。安装器的可选参数 `--setup-system` 依赖 `sudo -n`，除开启 linger 外，还会按已指定节点将用户加入 i2c 或 dialout 组。先核实系统组和权限，重新登录或重启后复查。
3. 按[接线与冷启动核查](diagnostics.md#核对板卡再读-imu)排查 UART 引导输出、串口占用、I²C3 复用及 C1 走线。只有已核对的设备树名称才传给 `--overlay`。安装器仅在安装目录生成 `armbianEnv.original` 和 `armbianEnv.candidate` 供人工比较，不修改 `/boot`。
4. 节点已核实可在首次初始化时传 `--bus` 和 `--port`。已有实机配置不一致时安装器拒绝覆盖。要补节点，先用 `make board-stop ARGS="--host zero-dev"` 停止服务，备份并在板上复核 `~/.local/share/microban-zero/config.json`，修改 bus 和 port 后按相同值重新初始化和部署。先读 IMU 身份，再检查单颗已知 ID 的舵机。芯片 ID 匹配不能替代逐板采证。
5. 上板复测断网、重启、更新及 `make rollback ARGS="--host zero-dev"`。记录系统版本和实际回包，再按[固件验收清单](firmware.md)推进。下文为后续正式版设计，`make deploy-model` 尚未实现。

## 正式发布计划

参考 [kissqy 的镜像](https://github.com/kissqy/Microduck-kissqy/releases/tag/console-studio-v313)和[中控台](https://github.com/kissqy/Microduck-kissqy/releases/tag/console-studio-v402)，提供两份下载。以下文件名为示例。

- **`Microban-Zero-R1.img.xz`** 用于首次安装、系统级变更和故障重装。在干净的母卡上用同一安装器预装控制服务和通过验收的默认模型。排除机器身份、SSH 密钥、网络凭据、标定与日志后，离线缩容、压缩并生成校验值。
- **`Microban-Studio-v1.0.zip`** 包含电脑端中控台和配套离线更新包，可查看版本、升级控制程序、切换模型或回滚。

用户刷卡后，ZERO 首次启动时扩容、生成本机身份和 SSH 主机密钥，并开启临时热点。完成配网后关闭热点，用户通过中控台连接 ZERO，完成[逐机标定](diagnostics.md#使用中控台)。

**系统、控制固件和运动模型各自管理版本。** 控制固件指 ZERO 上的控制程序及运行依赖。中控台不改写引导程序、内核、设备树或舵机内部固件。

## 运动版的升级与回滚计划

1. **核对状态。** 确认已卸力，更新期间禁止使能。逐机标定、网络配置和运行日志独立存放，升级和回滚均不覆盖。整卡重刷前需另行备份。
2. **校验候选版本。** 在独立目录核对文件摘要、系统与硬件兼容性、[关节顺序](../configs/joints.json)和[策略接口](../src/mb/policy.py)。拒绝 `MOCK` 或不兼容模型。缺少有效标定或模型时只开放诊断。
3. **切换并自检。** 用一份清单绑定控制程序、依赖和模型版本，原子切换清单后重启服务。传输或校验失败保留原版本，启动自检失败自动恢复上一组可用版本。命令行和中控台均显示实际运行版本和失败原因。
4. **现场使能。** 正式镜像中的服务开机自启，启动、升级和回滚后均保持 `DISARMED`。通过[实机检查](../MVP.md#5-安全规则和必须失败的测试)并由操作者现场确认后，才允许上力。

先在 M3 验证命令行离线安装、单独换模型、传输中断和回滚。通过后再接入中控台升级，最后用空白 TF 卡复测首次配网、标定和升级全流程。
