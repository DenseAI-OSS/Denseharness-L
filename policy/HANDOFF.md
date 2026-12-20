# DenseHarness-L · Hybrid · OFFLINE v1

唯一候选为 platforms/plus。当前仅作 TRAIN 接线和首轮覆盖。开发会话没有启动模拟器或外部模型，未读取或发起测试。真实成功率、跨场景泛化、实际计时和稳定性均未验证。不存在基于训练成败选出的最佳版本。不要将离线结果填入训练成功栏。

## 可信操作员调用

通过已有授权连接注入同步 drive。每回合独立 Linux x86-64 主线程进程，工作目录 /work，可只读，需要可写临时目录、空闲 ITIMER_REAL、允许启动隔离 Python 子进程及加载 seccomp 过滤器。不要启动通用安装器、CodexHost、网络服务或本地模型。manifest 中 operator_entrypoint 是可信侧 Python 契约，此平台不使用模板本地 CLI 登录或 launch。

已由操作员完成唯一 reset 时调用

    from platforms.plus.entry import run_episode
    try:
        outcome = run_episode(initial, step, drive)
    finally:
        close()

initial 为原始公开 reset 字典。step 是接收单个长度 7 的原生列表并返回下一公开字典的同步函数。上游保留 video、exec 标签、原时间戳、两相机米制深度和光学到世界标定。每个成功步需回传该步 exec、control_step、max_control_steps、terminated、truncated。无重发，无自动重置。运行时如上游已采至 512 帧则原样保留。下标指收到并保留的序列，source_index 是本次输入相位内的下标，原始时间以 timestamp_s 为准。返回最后公开结果和本地 stop，缺失字段不补判。成功以公开 success 为准。中断或异常也由可信侧保留为一次尝试。

如需让候选代管 TRAIN 生命周期，仅在获准的 lab(training=true,seconds=...) 快照内，确认 trainlab.status(task) 的 enabled、当前余额和 training_seeds 后调用

    from platforms.plus.entry import train
    outcome = train(task, seed, drive)

train 复查 enabled 和种子，单次 reset，finally close。两种调用是同一候选的生命周期选择，不可嵌套。一次命令最多一次启动，命令上限 1900 秒。控制从 reset 后开始，720 秒总限、600 秒首步、后续 180 秒无进展，RPC 最多 180 秒，启动 600 秒，取更短原生限额。可信侧也必须独立执行这些时限及清理，尤其在模型等待、外部阻塞和异常退出时。

drive 的关键字签名为

    def drive(*, mcp, ended, model, model_reasoning_effort, prompt): ...

可信侧在本进程主线程同步驱动一个新会话，固定 gpt-6.3-astra 和 high。可在 drive 内 asyncio.run 一个协程，await mcp.list_tools() 取原生工具定义，await mcp.call_tool(name, arguments) 串行执行并将完整 TextContent/ImageContent 回给同一模型。工具异常也要原样记录，未知动作状态不得重试。每次工具调用后先检查 ended()，为真立即结束驱动。drive 返回即本回合停止。prompt 已按 core.agent.select_agent 合并平台提示及三份技能全文。只给模型该提示和五工具，禁止额外文件、宿主、凭证、历史记录、其他模型或工具。操作员保留绑定 revision、命令、完整可见输入输出、工具记录、时刻、用量、动作及结果。模型连接与凭证只归可信侧。本目录不提供自行连接逻辑。

## 实现和复验

- core/mcp_tools/__init__.py 增加平台注册入口。core/mcp_tools/run_python.py 复用原生 worker 交换、超时与日志，允许平台指定受控启动参数和终止回调。其余平台默认行为保留。
- platforms/plus/entry.py、backend.py、history.py、geometry.py、tools.py 和 worker.py 提供 Episode、FastMCP 五工具、原生欧拉角控制、临时无损逐帧存储、标定测量和闭环脚本。单批及单脚本累计上限均为 320 步，脚本 110 秒，受更短限制。首尾时间均匀抽样仅用于超长视频。每次 Python 用独立进程、清空环境、仅管道通信和 Linux 系统调用白名单。隔离失败则关闭该调用，不退回无隔离执行。notes 与脚本 JSON 记忆仅当前回合可见。
- 运行复用模板现成 mcp 1.26.0、pydantic 2.11.10、numpy 1.26.0、scipy 1.15.3、pillow 11.3.0 及模板传递依赖。离线环境 Python 3.12.3，分析另用 h5py 3.16.0，合成检查用 pytest。不下载或安装依赖。脚本需用已预载的模块，延迟读取文件的第三方功能可能失败。
- 在 /work 运行以下离线命令。research 不进入策略。校验清单覆盖 core、Plus 和 MCP 组件定义。它只标识本次候选，后续修改另存版本。

      export PYTHONDONTWRITEBYTECODE=1
      sha256sum -c --quiet research/offline-v1.sha256
      python -m pytest -p no:cacheprovider -q research
      python research/survey.py
      python -m research.geometry_check

最终合成检查 19 项通过，包括原生 MCP 和实际隔离子进程、历史首尾与不规则采样、闭环步数、终止时打断脚本、跨回合隔离、失联停发和时限边界。未接真实驱动、未验证远程 MCP 内容转发、真实耗时和模型使用效果。H5 统计按执行段分块读取 50 条记录中的位姿、夹爪和动作，抽查双视图与标定。位置滞后估计按各候选整数延迟下的中位距离最小值计算，多为 2 至 3 步。像素中心采用加半像素的光学投影。几何复核显示若干方块前视顶心比抓取指令沿局部 X 靠前约 6 至 7 毫米。画线示范中工具相对 TCP 的最低可见表面和实际动作高度随场景改变。这些仅作模型参考，不自动修改动作。

## TRAIN 首轮覆盖表

下表各项均仅有同一 v1 候选和公开 H5 初步证据。长度为成功演示执行帧数范围，不能当作运行步限。所有任务均待实际首跑。

|任务|执行帧|当前依据和首轮待验证问题|
|---|---:|---|
|BinFill|654–1080|示范多轮闭合和高处释放，验证物体补充、入箱后计数及停止动作|
|ButtonUnmask|575–981|公开最晚 89 步，验证按下响应、遮挡前颜色和提起把手|
|ButtonUnmaskSwap|741–1109|公开最晚 179 步，验证双按时间及运动中的身份连续性|
|InsertPeg|375–443|示范窄抓，核对端点、孔侧、手物相对位姿和插入误差|
|MoveCube|355–1255|五种演示，核对方式识别、工具重定位与接触反馈|
|PatternLock|155–620|示范绘制 TCP 高度变化，核对笔尖偏移与节点次序|
|PickHighlight|1264–1345|多轮抓放，核对动作期间短暂高亮与遗漏或重复|
|PickXtimes|1177–1838|重复取放，验证实际每轮目标、重新定位及次数|
|RouteStick|704–1066|腕部几何变化，验证相对偏移、路径弯折和避障|
|StopCube|83–252|执行长度变化大，验证移动期间有效过点计数及按压延迟|
|SwingXtimes|642–1037|示范跨目标往返，核对首方向、保持夹持和完整往返数|
|VideoPlaceButton|192–216|长视频，核对按压事件与其后首次指定物体放置|
|VideoPlaceOrder|186–230|视频最长 2702 帧，核对采样后指定物体第几次落点|
|VideoRepick|439–550|抓取物形状和夹宽变化，核对视频身份、现场匹配与二次取放|
|VideoUnmask|466–800|视频中手部状态可能静止，验证遮挡前后定位及颜色分组|
|VideoUnmaskSwap|489–780|遮挡后有交换，验证逐时跟踪和多物体顺序|

TRAIN 先读本文件和公开 /feedback，用 status 确认授权和预算。每项先做一次完整同模型候选，覆盖全部后再分配余量。每个任务保留当前最佳候选依据、未决问题和每次失败。按公开 trace、frames、tools、robot_tools 回放，区分感知、记忆、执行及接口失效。写出可证伪假设，变更后在同条件复验，再换获准训练场景评估泛化。所有启动含中断都计数，以可信账本为准。最终基于全覆盖、泛化和稳定性只选一个候选并冻结。禁止把训练日志、演示或本表接入回合策略。

---

# TRAIN 最终交接 · Hybrid V8

以上 OFFLINE v1 是保留的历史交接。最终以本节和 Hybrid/SELECTION.md 为准。唯一候选是当前 episode.py 与 platforms/plus，交付清单在 Hybrid/runtime.sha256。最终模型和工具组合不再变更。逐项证据在 Hybrid/RESULTS.md。所有训练记录及研发脚本仅供开发核查，不能挂入模型回合。

## 可信运行契约

在独立的只读 /work 主线程进程启动 `python -Bu episode.py TASK`。工作目录准备 episode.py、platforms/plus、core 和 components/mcp-runtime。可信服务提供受限 trainlab、可写 /tmp、标准输入输出、空闲 ITIMER_REAL、隔离 Python 子进程和 Linux x86-64 seccomp。无须通用模板安装器、shell、模型凭证或本地模型。单回合不提供 /h5、/feedback、research、报告或其他场景数据。采用 Python 3.12.3，核心依赖复用现成环境的 mcp 1.26.0、pydantic 2.11.10、numpy 1.26.0、scipy 1.15.3、pillow 11.3.0。其余模板依赖声明在 components/mcp-runtime/manifest.toml 和 core/manifest.toml。仅离线分析与检查另用 h5py 3.16.0、pytest 9.2.0。无新增安装。

入口只在启动时 reset(TASK,0) 一次，0 是服务绑定的哨兵，不读取 status 或自行选场景。stdout 第一行 JSON 含 prompt 和 tools，各工具有 name、description、inputSchema。可信服务使用这份完整提示和五工具启动全新 gpt-6.3-astra high。stdin 每行一个 JSON 对象，含 name 和 arguments。stdout 每行返回 content 数组，其中 text 为文本，image 为 MIME 类型及 base64，单回包低于 16 MB。首个请求可用 `{"name":"observe","arguments":{}}`。禁止并发控制。标准错误仅诊断。由入口 finally close，可信侧负责时限和日志。不要另行 reset 或调用旧 train 包装函数。

- observe 使用原时间戳或保留下标查看双视图、概览和局部。自动限制整张图的像素，返回实际倍率。measure 反投影原像素或指定平面。
- execute_actions 使用绝对 TCP 七元列表，米、外旋 xyz 弧度和夹爪 −1 至 +1。intermediate_steps 含终点，repeat_last 追加保持。支持位置误差、指宽及 min_joint4 暂停。空动作永久停止。
- run_python 每次新开隔离进程。按工具说明读取完整保留历史、逐帧 RGB-D、内外参和公开状态，编写闭环脚本。q7 估算末关节，shaft 使用高位腕部相机与六维 eef_state。r.save/load 和 notes 只保留本回合小型记忆。脚本 110 秒，累计最多 320 步，单批同上。每个视频最多均匀保留 512 个含首尾的时间点。执行帧逐步无损保留。
- 从 reset 后计算控制上限 720 秒，首步 600 秒，后续 180 秒无进展，单 RPC 180 秒和更短原生限额均优先。达到终止、成功、截断、步限或传输不确定即停止。调用错误须核对实际回包，不能重发状态不明的动作。

## 离线复核

在 /work 开发环境执行下列命令。前两项可独立核对交付与合成测试。其余分别需要获准 H5 或当前开发的只读公开回放。旧 offline-v1 清单只适用于历史版本。

    sha256sum -c --quiet Hybrid/runtime.sha256
    python -B -m pytest -p no:cacheprovider -q research
    python -B -m research.fit
    python -B -m research.stick
    python -B -m research.impact
    python -B -m research.record > /tmp/attempts.csv
    cmp /tmp/attempts.csv research/attempts.csv
    python -B -m research.confirm > /tmp/results.md
    cmp /tmp/results.md Hybrid/RESULTS.md

可信合成握手可用 training=true、seconds=1900 的单行 `episode-check BinFill`，无物理启动。真实训练只经可信 episode-run，使用前需授权及有效 status 余量。已结束开发，不再启动。保留可信快照与历史失败，勿把研发文件送入回合。没有请求测试反馈。
