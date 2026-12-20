# DenseHarness

DenseHarness 通过平台适配器复用官方 Codex CLI、提示词、技能和五个机器人 MCP 工具。拿到通用骨架后，从「增加平台」开始接入。

## 运行

需要 Linux x86-64、Python 3.11（含 venv）、Git、bubblewrap 和官方 Codex CLI 0.172.0。录像需要 FFmpeg。平台环境和缓存装在 `.runtime/`，两个平台共用当前部署的 Codex 登录。

```bash
CODEX_HOME="$PWD/.codex" codex login -c 'cli_auth_credentials_store="file"'
```

### RoboDojo

需要兼容 Isaac Sim 5.1 / CUDA 12.8 的 NVIDIA 驱动和 Git LFS。

```bash
./denseharness install --platform robodojo
./denseharness --platform robodojo
```

首次安装从 RoboDojo 官方公开仓库获取评测器和 XPolicyLab，从官方 Hugging Face 仓库获取资产。把项目源码带到新机器后，执行同一条安装命令即可准备该机器的 `.runtime/`。

默认使用官方的布局队列评测一回 `general_pickup`。可追加 `--task stack_bowls --layout-id 4` 指定单个布局，或使用 `--eval-num 2` 增加官方队列的回合数，实际回合数取设定值与任务预设回合数中的较小值。

官方评测器负责仿真和评分，并接收末端位姿或关节角。末端位姿由官方 IK 求解，无解时仍可能消耗一步。可用 `max_position_error_m` 检查位置误差。

### RoboCasa365

```bash
./denseharness install --platform robocasa365
```

安装 RoboCasa 1.0.1 和 RoboSuite 1.5.2，将六个官方资产包（约 11 GB）保存在 `.runtime/downloads/platforms/robocasa365/assets/`，并解压到平台的 RoboCasa 源码目录。需要 `curl`。平台 Python 位于 `.runtime/platforms/robocasa365/venv/bin/python`，从 `.runtime/components/mujoco/venv/` 加载共享的 MuJoCo 3.3.1 和运行依赖。

目前可从这个 Python 直接使用官方 Gym 接口。使用 NVIDIA GPU 无窗口渲染时设 `MUJOCO_GL=egl`，创建环境时用 `split="pretrain"` 选择榜单使用的厨房分布。 [官方多任务评测](https://robocasa.ai/docs/build/html/benchmarking/multitask_learning.html)

### PiPER

本地求解器使用 Ubuntu 22.04 的 ROS 2 用户态，需要 CMake、C++ 编译器、APT 和 SSH。启动真机前，核对站点的 Python、控制器、相机和标定，并将站点的 SSH 登录私钥配置到 `.secrets/piper/ssh_key`。OpenSSH 使用默认的主机信任记录核验站点身份，例如当前用户的 `~/.ssh/known_hosts`。首次配置站点时，请先核对并登记主机公钥。

```bash
./denseharness install --platform piper
./denseharness --platform piper
```

PiPER 回合的 `cameras.mp4` 按 monitor 布局录制，左侧是正面相机，右上是左腕，右下是右腕。默认 10 fps，可用 `--recording-fps 0` 关闭录像。

### 配置和动作

`--platform` 选择 `platforms/<平台>/config.toml`。用 `./denseharness --platform piper --help` 查看可临时覆盖的配置项，RoboDojo 将 `piper` 换成 `robodojo`。

各平台的 `[agent]` 选择本回合的项目技能和公共 MCP 工具。以下配置只加载两个技能和三个工具。

```toml
[agent]
skills = ["arm-transit", "edge-grasping"]
mcp_tools = ["observe", "execute_actions", "measure"]
```

`skills` 填 `core/assets/skills/` 或 `platforms/<平台>/skills/` 下含 `SKILL.md` 的目录名。设为 `[]` 可以关闭全部项目技能。`mcp_tools` 必须包含 `observe` 和 `execute_actions`，可选 `measure`、`notes` 和 `run_python`。省略字段时默认开启全部公共技能或工具。可用 `--agent.skills '["arm-transit"]'` 或 `--agent.mcp-tools '["observe","execute_actions"]'` 覆盖单次运行。

平台的 `[agent]` 也可以覆盖 `model` 和 `model_reasoning_effort`。省略时使用公共 Codex 配置。单次运行可以传 `--agent.model gpt-6.2-astra --agent.model-reasoning-effort max`，生效值记录在 `run.json` 的 `session` 中。

同名技能优先加载当前平台的整个技能目录。`platforms/<平台>/prompt.md` 存在时，作为当前平台的完整回合提示词，否则使用 `core/assets/prompt.md`。选中的 Markdown 正文直接传给 Codex。

每个回合的 `run.json` 保存实际生效的配置 `config`、会话信息 `session` 和结果 `result`。运行中 `result.termination` 为 `null`，回合结束后更新为结束原因。

`timeout` 用秒表示回合的时间上限，`--timeout 0` 表示回合无时限。

各平台的 `[checks]` 可以设置重投影误差上限 `max_reprojection_error_px` 和越障腕姿旋转上限 `max_clearance_wrist_rotation_rad`。缺省分别是 `2.0` 像素和 `0.001` 弧度。某项填 `"null"` 可跳过对应检查，例如 `--checks.max-reprojection-error-px null` 可以临时跳过重投影超限判定。`run.json` 用 `null` 记录关闭项。

重投影误差上限同时用于 `measure` 和越障测点，关闭后仍返回实测的像素误差。越障腕姿检查关闭后，仍按拍摄时的测点和路径的高度变化计算净空。

`observe` 同时返回末端位姿和实测关节角。每个非空批次用 `action_type` 选择 `ee` 或 `joint`，字段见 `observe.action_dimensions`，跟踪容差由调用方指定。回位时取 `observe.home.targets` 的标称关节角，并另填夹爪目标。空动作批次结束回合。

## 导出

给新平台接入时，可以导出通用骨架。

```bash
./denseharness export --output ./DenseHarness-core
```

骨架包含公共提示词、技能、MCP 工具、平台接口和全部共享组件的安装定义。`platforms/` 只含 `__init__.py`。把整个文件夹交给接入方后，从下方「增加平台」开始。

要交付某个已有平台，在导出命令中指定平台。

```bash
./denseharness export --platform piper --output ./piper-deploy
cd ./piper-deploy
./denseharness install --platform piper
```

输出目录必须尚未存在。单平台导出按清单选出核心、指定平台和依赖组件。导出复制普通文件，跳过插件目录中的隐藏文件和 Python 缓存。默认在目标目录安装时获取第三方依赖。指定平台时可以加 `--offline` 提前打包安装材料。

在导出目录重新登录 Codex，PiPER 也在该目录配置 SSH 连接。

## 增加平台

在 `platforms/` 新增平台目录，提供 `manifest.toml`、`config.toml` 和适配器。用 `requires` 引用 `components/` 中的依赖，按 `core/backend.py` 实现观测和动作接口，再调用 `core.runner.run_episode`，将本次运行生效的完整配置传给 `config`。

在该副本的根目录运行 `./denseharness install --platform <新平台>` 安装依赖，再运行 `./denseharness --platform <新平台>` 启动。

每个平台的运行文件集中在 `.runtime/platforms/<平台>/`，其中 `venv/` 存放 Python 环境，`sources/` 存放平台源码和资产。组件自己的运行文件放在 `.runtime/components/<组件>/`。需要 Isaac Sim、Isaac Lab 和 cuRobo 的平台在 `requires` 中引用 `components/isaac-runtime` 即可复用同一个共享环境，平台专用包仍装进各自的 `venv/`。

兼容当前 MuJoCo 版本和依赖的环境可在 `requires` 中引用 `components/mujoco`。安装器将同一份组件包加入各平台的 Python 搜索路径。

每个回合从通用的 `.runtime/components/mcp-runtime/venv/` 启动 MCP 服务。服务通过本地连接把观测和动作请求交给平台。机器人脚本仍通过 `run_python` 使用当前平台自己的环境。RoboDojo 的 policy server 专用包在平台目录的 `policy-server/packages/`。

## 验证

在完整源码目录中，用已安装平台的 Python 环境运行模拟测试。

```bash
test_env=.runtime/platforms/piper
mcp_packages=.runtime/components/mcp-runtime/venv/lib/python3.11/site-packages
PYTHONPATH="$mcp_packages" "$test_env/venv/bin/python" -B -m unittest discover -s tests -v
```

在测试命令前加 `DENSEHARNESS_TEST_NATIVE=1` 可同时验证原生 bubblewrap 计算进程。
