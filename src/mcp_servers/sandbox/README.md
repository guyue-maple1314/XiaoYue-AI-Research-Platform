# sandbox MCP Server（T5）

RoboScientist 的代码执行沙箱：执行 agent 自动生成的实验脚本，默认**禁网**、限额、可回收、可复现。双后端：

| 后端 | 安全边界 | 用途 |
| --- | --- | --- |
| `local`（默认） | 白名单环境变量 + `-s` 禁 user-site（venv 下直启 base 解释器，沙箱自控 PYTHONPATH 引导科学包）+ AST 静态门禁 + `sys.addaudithook` 运行时拦截 + Windows Job Object（POSIX `setrlimit`/进程组）限内存/CPU/活动进程数/超时 | Windows 无 Docker 开发、本机快速迭代 |
| `docker` | `docker run --network=none --read-only --memory --cpus --user --tmpfs /tmp` + 卷挂载 workdir；记录镜像 digest 与包版本快照 | 评测/交付复现 |

## 双层防御

1. **静态门禁（父进程 AST，不起子进程）**：封禁网络/进程/原生库导入（socket/urllib/requests/httpx/subprocess/ctypes/multiprocessing/threading…，`urllib.parse` 精确放行）；封禁 `os.system/popen/exec*/spawn*/fork/kill/startfile`、`shutil.rmtree/move`、`__import__/eval/exec/compile/input/breakpoint`。违规返回 `RS2xxx` 结构化定位（行/列/符号）。
2. **运行时审计（子进程内 `_runner.py`）**：`socket.connect/bind/getaddrinfo` → RS1001；进程派生 → RS1002；workdir 之外写/删/改名/建链/改权 → RS1003；`ctypes.dlopen` → RS1004。可兜住 `importlib.import_module(...)` 等动态绕过。

## 工具契约

- `run_python(source, timeout_sec?, memory_mb?, cpu_count?, stdin_data?, env_vars?, backend?)` → `ExecutionResult`：`status`（success/runtime_error/timeout/policy_violation/backend_error）、exit_code、stdout/stderr（各截断 1MB）、duration、violations、artifacts（相对路径/大小/sha256）、env 快照（Python/平台/科学包版本/镜像 digest）。
- `lint_python(source)` — 只静态检查不执行。
- `list_artifacts(run_id)` — 产物清单（扫描 `$ROBO_DATA_DIR/sandbox/runs/<run_id>`）。
- `env_snapshot(backend?)` — 可复现性快照。
- `list_backends()` — local/docker 可用性探测。

每次 run 在独立临时工作目录执行；agent 只能写该目录；stdin 经管道注入；env 仅透传最小白名单，agent 禁止覆盖任何 `PYTHON*` 变量（沙箱自身用 PYTHONPATH 引导 venv 包目录，与 agent 输入隔离）。

## 启动

```bash
pip install -e ".[mcp]"
python -m mcp_servers.sandbox.server     # 或 robo-sandbox
```

Docker 后端需先构建科学计算镜像（T17 交付）：`docker build -f docker/Dockerfile.core -t robo-scientist-core:dev .`。

## 测试

```bash
pytest tests/mcp_servers/sandbox -v
```

覆盖：白名单计算脚本成功+产物 sha256、运行时异常、死循环超时杀树、静态拦截不起进程、audit 拦越界写/动态联网/动态建子进程、非法 env 拒绝、快照、docker 不可用时报错。
