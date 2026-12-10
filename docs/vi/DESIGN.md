# Thiết kế: Durable State Machine Agent

Đây là bản dịch tiếng Việt. Bản tiếng Anh [DESIGN.md](../DESIGN.md) là nguồn chuẩn (source of truth).

Tài liệu này định nghĩa state (trạng thái), graph, các interface, chính sách và kiểm thử của agent. [ARCHITECTURE.md](ARCHITECTURE.md) giải thích hệ thống và lý do đằng sau những lựa chọn này. Các mã yêu cầu (FR, NFR, AC) tham chiếu tới [PRD.md](PRD.md).

## Schema state của agent

State của graph là một `TypedDict` chỉ chứa giá trị JSON. Các giá trị đi qua ranh giới activity (tác vụ) mà không cần payload converter tùy chỉnh.

```python
MAX_RESEARCH_ATTEMPTS = 3      # FR-6. Giới hạn vòng lặp duy nhất trong agent.
PASS_THRESHOLD = 0.7           # Điểm bằng hoặc cao hơn giá trị này là đạt.
RECURSION_LIMIT = 12           # Chốt chặn dự phòng. Một lượt chạy đúng dùng tối đa 8 bước cho mỗi lần gọi graph.

Outcome = Literal["completed", "rejected", "retry_limit_reached"]
Verdict = Literal["pass", "fail"]
Decision = Literal["approve", "reject"]

class ResearchState(TypedDict, total=False):
    run_id: str                       # Workflow ID, hiển thị cho người dùng. Gán một lần khi bắt đầu.
    execution_id: str                 # Run ID của Temporal. Xác định phạm vi cho operation ID. Gán một lần khi bắt đầu.
    question: str                     # Gán một lần từ input của workflow.
    failures_before_pass: int | None  # Kịch bản mock: 0, 1 hoặc 2. None nghĩa là mọi lần đánh giá đều thất bại.
    plan: list[str]                   # Do plan ghi.
    attempts: int                     # Số lần research đã xong. Chỉ research ghi.
    findings: str                     # Kết quả research mới nhất. Do research ghi.
    score: float                      # Điểm mới nhất. Do evaluate ghi.
    verdict: Verdict                  # Kết luận mới nhất. Do evaluate ghi.
    decision: Decision                # Do request_approval ghi.
    final_answer: str                 # Do answer ghi.
    outcome: Outcome                  # Do answer, request_approval hoặc stop_at_limit ghi.
```

Các bất biến sau luôn đúng ở mọi bước:

- `attempts` luôn nằm trong khoảng từ 0 đến `MAX_RESEARCH_ATTEMPTS`.
- `request_approval` chỉ chạy khi `verdict == "pass"`.
- `final_answer` chỉ tồn tại khi `outcome == "completed"`.
- `outcome` được gán đúng vào lúc graph đến `END`.

## State machine (máy trạng thái)

```mermaid
stateDiagram-v2
    [*] --> plan
    plan --> research
    research --> evaluate
    evaluate --> request_approval: verdict = pass
    evaluate --> research: verdict = fail và attempts < 3
    evaluate --> stop_at_limit: verdict = fail và attempts = 3
    request_approval --> answer: decision = approve
    request_approval --> rejected: decision = reject
    answer --> completed
    stop_at_limit --> retry_limit_reached
    completed --> [*]
    rejected --> [*]
    retry_limit_reached --> [*]

    note right of request_approval
        interrupt(): lượt chạy chờ một cách bền vững
        cho đến khi update decide đến
    end note
```

Ba trạng thái kết thúc là các giá trị của `outcome`. Temporal bổ sung một trạng thái đóng thứ tư, `Failed`, khi một activity dùng hết số lần retry (thử lại). Trạng thái đó là lỗi hạ tầng, không phải kết quả của agent.

## Trách nhiệm của từng node

| Node | `execute_in` | Operation ID | Đọc | Ghi |
| --- | --- | --- | --- | --- |
| `plan` | activity | `{execution_id}/plan/0` | `question` | `plan`, `attempts = 0` |
| `research` | activity | `{execution_id}/research/{attempts + 1}` | `question`, `plan`, `attempts` | `findings`, `attempts + 1` |
| `evaluate` | activity | `{execution_id}/evaluate/{attempts}` | `findings`, `attempts`, `failures_before_pass` | `score`, `verdict` |
| `request_approval` | workflow | không có | `findings`, `score`, `attempts` | `decision`. Khi reject, node này còn ghi `outcome = "rejected"`. |
| `answer` | activity | `{execution_id}/answer/0` | `question`, `findings` | `final_answer`, `outcome = "completed"` |
| `stop_at_limit` | workflow | không có | không đọc gì | `outcome = "retry_limit_reached"` |

Mọi node activity đều theo cùng một khuôn mẫu: dựng operation ID từ state, gọi `ledger.perform(op_id, work)`, rồi trả về kết quả đã lưu dưới dạng cập nhật state. Callable `work` gọi một hàm thuần (pure function) trong `mocks.py`.

Các node activity là hàm `def`. Plugin chạy chúng trong một thread pool, nên thao tác I/O file có tính chặn (blocking) trong ledger (sổ ghi) không chặn event loop của worker.

`request_approval` gọi `interrupt()` (ngắt) một lần. Payload của interrupt chứa `findings`, `score` và `attempts`, là những thông tin mà query status hiển thị cho người duyệt.

Evaluator mock có tính tất định. Lần thử `n` thất bại khi `failures_before_pass` là `None` hoặc `n <= failures_before_pass`. Lần thử thất bại nhận điểm 0.4, còn lần thử đạt nhận 0.9. Văn bản mock được dựng từ template và hash của câu hỏi, nên cùng một input luôn cho cùng một output (FR-14, AC-15).

## Quy tắc chuyển trạng thái có điều kiện

Toàn bộ logic rẽ nhánh nằm trong hai hàm định tuyến. Cả hai đều là hàm thuần của state và chạy trong workflow.

`route_after_evaluate(state)`:

| `verdict` | `attempts` | Node tiếp theo |
| --- | --- | --- |
| `pass` | bất kỳ | `request_approval` |
| `fail` | `< MAX_RESEARCH_ATTEMPTS` | `research` |
| `fail` | `== MAX_RESEARCH_ATTEMPTS` | `stop_at_limit` |

`route_after_decision(state)`:

| `decision` | Node tiếp theo |
| --- | --- |
| `approve` | `answer` |
| `reject` | `END` |

Vòng lặp research được giới hạn bởi điều kiện trên edge, chứ không phải bởi một bộ đếm trong code workflow. `research` là node duy nhất ghi `attempts`, và mỗi lần nó tăng `attempts` đúng một đơn vị. Vì vậy `research` chạy tối đa `MAX_RESEARCH_ATTEMPTS` lần. `RECURSION_LIMIT` là lớp bảo vệ thứ hai, phòng khi có lỗi định tuyến.

## Ranh giới module và interface

```text
src/durable_state_machine_agent/
  state.py      ResearchState, Outcome, Verdict, Decision, constants. Imports nothing from the package.
  mocks.py      Pure, deterministic functions. No I/O.
  ledger.py     The file-backed mock ledger. The only module that writes files.
  graph.py      Node functions, routing functions, and build_graph(). Worker side only.
  workflow.py   ResearchWorkflow plus the RunInput, RunStatus, and RunResult types.
  settings.py   Settings.from_env(). Read by the CLI and the worker, never by workflow code.
  worker.py     build_worker() and run_worker().
  cli.py        The dsma entry point (argparse).
```

Các phụ thuộc chỉ đi theo một chiều: `cli -> workflow -> state`, và `worker -> graph -> (state, mocks, ledger)`. `workflow.py` không import `graph.py`, `mocks.py` hay `ledger.py`. Nó lấy graph theo tên, nên sandbox của Temporal không bao giờ nạp code phía worker.

### `mocks.py`

```python
def make_plan(question: str) -> list[str]: ...
def do_research(question: str, plan: list[str], attempt: int) -> str: ...
def score_findings(attempt: int, failures_before_pass: int | None) -> tuple[float, Verdict]: ...
def write_answer(question: str, findings: str) -> str: ...
```

### `ledger.py`

```python
class Ledger:
    def __init__(self, root: Path, crash_at: str | None = None) -> None: ...
    def perform(self, op_id: str, work: Callable[[], dict]) -> dict: ...
    def calls(self, op_id: str) -> int: ...       # Số lần một activity yêu cầu op_id.
    def executions(self, op_id: str) -> int: ...  # Số lần work() bắt đầu chạy cho op_id.
```

`perform` thực hiện các bước sau:

1. Ghi nối thêm (append) một bản ghi call.
2. Nếu đã có kết quả được lưu cho `op_id`, trả về kết quả đó.
3. Nếu chưa, ghi nối thêm một bản ghi execution, chạy `work()`, rồi lưu kết quả bằng thao tác create-if-absent nguyên tử: ghi một file tạm, sau đó tạo hard link từ file đó sang tên cuối cùng.
4. Nếu một lần thử khác đã lưu kết quả trước, trả về kết quả đó.

Nhờ vậy, các lần thử chạy chồng lấn nhau đều hội tụ về một kết quả đã lưu duy nhất, và bộ đếm execution phản ánh mọi lần work thực sự chạy. Bộ đếm được ghi trước khi work chạy, nên dù tiến trình bị kill ở bất kỳ thời điểm nào cũng không thể che giấu một lần execution.

Ledger giữ hai bộ đếm cho mỗi operation ID. `calls` chứng minh rằng Temporal không chạy lại một activity đã hoàn tất (AC-12). `executions` chứng minh rằng một activity được retry không lặp lại tác dụng phụ của nó (AC-13). Nếu cơ chế khử trùng lặp bị hỏng, `executions` tăng lên 2 và test thất bại.

`crash_at` là một hook dành cho test, được gán từ `DSMA_CRASH_AT=<op_id>:<phase>`. Phase là `before_work` hoặc `after_work`. Khi `perform` chạm tới điểm đó, nó ghi file `<root>/crash-point.reached` rồi chặn (block) lại, để test có thể kill worker đúng tại chỗ đó.

### `graph.py`

```python
def build_graph(ledger: Ledger, activity_options: dict) -> StateGraph: ...
def route_after_evaluate(state: ResearchState) -> Literal["research", "request_approval", "stop_at_limit"]: ...
def route_after_decision(state: ResearchState) -> Literal["answer", "__end__"]: ...
```

Các hàm node là closure bao lấy `ledger`. Plugin hỗ trợ dùng closure làm node vì nó đặt tên mỗi activity là `<graph>.<node>`. Worker đăng ký graph với tên `"research"`.

### `workflow.py`

```python
@dataclass
class RunInput:
    question: str
    failures_before_pass: int | None = 0

@dataclass
class RunStatus:
    run_id: str
    execution_id: str
    step: str                  # Node xong gần nhất, "starting" hoặc "awaiting_approval".
    attempts: int
    verdict: Verdict | None
    waiting_for_approval: bool
    pending_review: dict | None  # Payload của interrupt trong lúc chờ.
    outcome: Outcome | None

@dataclass
class RunResult:
    run_id: str
    outcome: Outcome
    attempts: int
    final_answer: str | None

@workflow.defn
class ResearchWorkflow:
    @workflow.run
    async def run(self, input: RunInput) -> RunResult: ...
    @workflow.query
    def status(self) -> RunStatus: ...
    @workflow.update
    async def decide(self, decision: Decision) -> None: ...
```

`run` compile `graph("research")` với một `InMemorySaver` và dùng `thread_id = workflow_id`. Nó gọi graph tối đa hai lần, trong một vòng lặp `for` gồm hai vòng. Vòng đầu khởi động graph. Vòng thứ hai resume graph bằng `Command(resume=decision)`.

Mỗi vòng đọc `astream(stream_mode="updates")` và cập nhật snapshot `RunStatus` sau mỗi node. Một chunk `__interrupt__` sẽ bật `waiting_for_approval`. Sau đó workflow gọi `workflow.wait_condition()` không kèm timeout (thời gian chờ tối đa). Một prototype đã xác nhận cấu trúc của các chunk và hành vi resume. Sau vòng cuối, `run` dựng `RunResult` từ `await app.aget_state(config)`. Chunk cuối của stream chỉ chứa cập nhật của node cuối cùng, nên nó không phải là nguồn dữ liệu đầy đủ.

`decide` không có validator (bộ kiểm tra hợp lệ). Handler thực hiện các bước sau:

1. Chạy `await workflow.wait_condition(lambda: True)`. SDK chỉ kiểm tra điều kiện sau khi mọi coroutine sẵn sàng đã chạy xong, nên coroutine chính sẽ xử lý trước mọi kết quả activity trong cùng activation.
2. Nếu lượt chạy không ở trạng thái chờ phê duyệt, hoặc đã có quyết định, raise `ApplicationError("run is not waiting for approval (step: <step>)")`. Client nhận được `WorkflowUpdateFailedError`. State của lượt chạy không thay đổi.
3. Ngược lại, lưu quyết định. Coroutine chính thức dậy từ `wait_condition` và resume graph.

Một validator sẽ đọc state từ trước kết quả activity cuối cùng, và các lần từ chối của nó không để lại dấu vết nào trong history (lịch sử sự kiện). Quá trình review đối kháng (adversarial review) đã chứng minh thiết kế đó từ chối cả những quyết định hợp lệ. Xem [ARCHITECTURE.md](ARCHITECTURE.md#các-phát-hiện-từ-đánh-giá-đối-kháng).

### `worker.py` và `settings.py`

| Biến | Mặc định | Dùng bởi |
| --- | --- | --- |
| `TEMPORAL_ADDRESS` | `localhost:7233` | CLI và worker |
| `DSMA_TASK_QUEUE` | `durable-research` | CLI và worker |
| `DSMA_DATA_DIR` | `.data` | Worker (thư mục gốc của ledger là `$DSMA_DATA_DIR/ledger`) |
| `DSMA_ACTIVITY_TIMEOUT_SECONDS` | `10` | Worker. Test hạ giá trị này để retry nhanh hơn. |
| `DSMA_CRASH_AT` | không đặt | Worker. Chỉ dùng cho test. |

`build_worker()` tạo một `LangGraphPlugin(graphs={"research": build_graph(...)})`. Nó cũng đặt `workflow_failure_exception_types=[GraphRecursionError]`.

## Hợp đồng lệnh CLI

Entry point (điểm vào) là `dsma`, một console script khai báo trong `[project.scripts]`. Output là các dòng `key: value` thuần, để script và test có thể parse.

| Lệnh | Tác dụng | Output | Mã thoát |
| --- | --- | --- | --- |
| `dsma worker` | Chạy một worker cho đến khi bị dừng. | Các dòng log | 0 khi nhấn Ctrl+C |
| `dsma start QUESTION [--failures {0,1,2,always}] [--run-id ID]` | Khởi động `ResearchWorkflow`. Run ID mặc định là `research-<8 hex>`. Run ID đã tồn tại sẽ bị từ chối. | `run_id: ...` | 0, hoặc 1 nếu ID đã tồn tại |
| `dsma status RUN_ID` | Gọi describe cho lượt chạy và query `status`. Query hoạt động trên cả lượt chạy đang mở lẫn đã đóng, và cần có một worker đang chạy. | `run_id`, `temporal_status` (Running, Completed hoặc Failed), `step`, `attempts`, `verdict`, `waiting_for_approval`, `outcome`. Trong lúc lượt chạy đang chờ, có thêm `findings` và `score`. | 0, hoặc 1 nếu không tìm thấy lượt chạy hoặc không có worker nào phản hồi |
| `dsma approve RUN_ID` | Gọi describe cho lượt chạy. Nếu lượt chạy đã đóng, lệnh từ chối quyết định mà không gửi đi. Nếu không, lệnh gửi `decide("approve")` và chờ kết quả. Lệnh cũng ánh xạ `RPCError` thành một lần từ chối, vì lượt chạy có thể đóng giữa hai lần gọi. | `decision: approve` | 0, hoặc 1 nếu quyết định bị từ chối. Thông báo là `run is not waiting for approval` kèm step, hoặc `run is closed (<status>)`. |
| `dsma reject RUN_ID` | Gửi `decide("reject")`. | `decision: reject` | Giống approve |
| `dsma result RUN_ID [--wait]` | In kết quả cuối cùng. Nếu không có `--wait`, lệnh trả về ngay khi lượt chạy vẫn đang mở. | `outcome`, `attempts`, `final_answer` | 0, 1 nếu lượt chạy thất bại hoặc không tìm thấy, 3 nếu lượt chạy chưa kết thúc |

Một quyết định bị từ chối giữ nguyên lượt chạy như cũ, nên bạn có thể gửi lại. Gửi lại chính là cách khôi phục cho trường hợp hiếm gặp bị từ chối do cache nguội (cold cache), được mô tả trong [ARCHITECTURE.md](ARCHITECTURE.md#mô-hình-khôi-phục-sau-sự-cố).

Gửi quyết định không đòi hỏi phải có worker đang chạy. Server giữ yêu cầu update cho đến khi một worker xử lý nó. Lệnh `approve` chờ cho đến khi một worker chấp nhận hoặc từ chối quyết định.

## Trình tự phê duyệt của con người

```mermaid
sequenceDiagram
    actor Reviewer
    participant CLI as dsma CLI
    participant T as Temporal server
    participant W as Worker (ResearchWorkflow)
    participant G as LangGraph

    W->>G: astream(input)
    G-->>W: updates: plan, research, evaluate (verdict = pass)
    G-->>W: __interrupt__ (findings, score)
    W->>W: waiting_for_approval = true
    W->>T: workflow task hoàn tất, đang chờ
    Note over T,W: Lượt chạy chờ một cách bền vững. Có thể trôi qua nhiều ngày. Worker có thể dừng rồi khởi động lại.
    Reviewer->>CLI: dsma status RUN_ID
    CLI->>T: query status
    T->>W: query (worker mới replay trước, nếu cần)
    W-->>CLI: awaiting_approval, findings, score
    Reviewer->>CLI: dsma approve RUN_ID
    CLI->>T: update decide("approve")
    T->>W: chạy handler decide
    W->>W: wait_condition(lambda: True), rồi kiểm tra waiting_for_approval
    W-->>CLI: đã chấp nhận
    W->>G: astream(Command(resume="approve"))
    G->>G: request_approval trả về decision
    G-->>W: updates: request_approval, answer (outcome = completed)
    W->>T: hoàn tất với RunResult
    Reviewer->>CLI: dsma result RUN_ID
    CLI-->>Reviewer: outcome: completed, final_answer
```

## Trình tự khôi phục sau crash

Ví dụ này làm crash worker sau khi lần thử 1 của `research` đã lưu kết quả vào ledger, nhưng trước khi Temporal ghi nhận activity là đã hoàn tất.

```mermaid
sequenceDiagram
    participant T as Temporal server
    participant W1 as Worker 1
    participant L as Mock ledger
    participant W2 as Worker 2

    W1->>T: plan hoàn tất (đã ghi vào history)
    T->>W1: chạy activity research, op research/1
    W1->>L: perform(run/research/1): calls = 1
    L->>L: executions = 1, work chạy, lưu kết quả
    Note over W1: kill -9 trước khi kết quả được trả về
    Note over T: không hoàn tất trước start_to_close_timeout
    T->>T: activity lần thử 1 bị timeout, lên lịch retry
    W2->>T: poll (lập trình viên khởi động worker mới)
    T->>W2: workflow task: replay history
    W2->>W2: replay plan từ history (plan không bị gọi lại)
    T->>W2: chạy activity research, lần thử 2, cùng op ID
    W2->>L: perform(run/research/1): calls = 2
    L-->>W2: kết quả đã lưu (executions vẫn là 1)
    W2->>T: research hoàn tất
    W2->>W2: tiếp tục với evaluate
```

## Chính sách retry và timeout

| Mục | Chính sách | Lý do |
| --- | --- | --- |
| Activity `start_to_close_timeout` | 10 s (`DSMA_ACTIVITY_TIMEOUT_SECONDS`) | Mock xong trong vài mili giây. Timeout là cách Temporal phát hiện worker đã chết giữa chừng một activity. |
| Activity `retry_policy` | Khoảng chờ ban đầu 1 s, hệ số backoff 2.0, khoảng chờ tối đa 10 s, tối đa 5 lần thử | Có giới hạn (NFR-6). Trường hợp xấu nhất cho mỗi node là khoảng 65 s (5 lần timeout 10 s cộng 15 s backoff) trước khi lượt chạy thất bại. |
| Activity `heartbeat_timeout` | Không đặt | Node `def` không thể gửi heartbeat, và các mock chạy rất ngắn. |
| Activity `schedule_to_close_timeout` | Không đặt | Số lần thử tối đa đã giới hạn tổng thời gian. |
| `retry_policy` và `TimeoutPolicy` của node LangGraph | Không dùng | Plugin từ chối cả hai. Temporal chịu trách nhiệm retry. |
| Execution timeout và run timeout của workflow | Không đặt | Việc chờ phê duyệt không có hạn chót (nằm ngoài phạm vi PRD). |
| Workflow task timeout | Mặc định của Temporal (10 s) | Giới hạn thời gian khôi phục khi worker chết giữa các activity. |
| Chờ phê duyệt | `wait_condition` không có timeout | Không tốn thời gian của worker trong lúc chờ (FR-8). |
| `recursion_limit` | `RECURSION_LIMIT = 12` | Chốt chặn dự phòng. `GraphRecursionError` làm lượt chạy thất bại, và workflow task không retry mãi mãi. |
| Tái sử dụng workflow ID | `REJECT_DUPLICATE` | Một run ID chỉ định danh một lượt chạy. `start` không thể vô tình tạo lượt chạy thứ hai. |

Tính idempotent (lặp lại không đổi kết quả) đến từ operation ID. Mỗi ID là hàm chỉ phụ thuộc vào state đã commit: execution ID, tên node và số thứ tự lần thử. ID giữ nguyên qua mọi lần retry và mọi lần replay (phát lại).

## Chiến lược kiểm thử

Test được tổ chức thành năm tầng. Mỗi tầng dùng môi trường rẻ nhất mà vẫn chứng minh được các tiêu chí của nó.

| Tầng | Môi trường | Mục đích |
| --- | --- | --- |
| Unit | pytest thuần, không có Temporal | Mock, bảng định tuyến, khử trùng lặp và bộ đếm của ledger, kiểm tra tĩnh |
| Workflow | `WorkflowEnvironment.start_local()` (dev server), worker chạy trong cùng process, cache mặc định | Các nhánh, giới hạn, quyết định, khởi động lại worker trong lúc tạm dừng |
| Tạm dừng dài | `WorkflowEnvironment.start_time_skipping()`, worker chạy trong cùng process, cache mặc định, không khởi động lại worker | Chỉ dành cho lần tạm dừng 72 giờ |
| Crash | `WorkflowEnvironment.start_local()`, worker chạy trong subprocess, `DSMA_CRASH_AT`, `SIGKILL`, `DSMA_ACTIVITY_TIMEOUT_SECONDS=3` | Process chết thật tại từng điểm crash. Một prototype khôi phục trong khoảng 14 s cho mỗi lần crash. |
| Replay | `temporalio.worker.Replayer` với cùng `LangGraphPlugin` | Tính tất định của các history đã ghi |

Có hai cách thiết lập được cố ý tránh. Một worker đặt `max_cached_workflows=0` mà đồng thời trả lời query status đã khiến các quyết định hợp lệ thất bại trong một số lượt chạy. Server time-skipping (tua nhanh thời gian) làm mất update sau khi worker khởi động lại. Thay vào đó, replay được kiểm chứng bằng Replayer và bằng các test crash, nơi mọi worker mới đều khởi động với cache nguội.

Mỗi test dùng run ID riêng và `DSMA_DATA_DIR` tạm riêng, nên bộ đếm của ledger không bao giờ bị lẫn giữa các test. Test tìm operation ID thông qua `RunStatus.execution_id`.

### Truy vết yêu cầu

| AC | Test | Tầng | Nội dung kiểm tra |
| --- | --- | --- | --- |
| AC-1 | `test_cli.py::test_start_prints_run_id_and_status` | Môi trường crash (dev server) | `dsma start` in ra `run_id`. `dsma status` trả về `step` trong vòng 5 s. |
| AC-2 | `test_workflow.py::test_zero_failures_approved` | Workflow | Outcome `completed`. `executions` bằng 1 cho plan, research/1, evaluate/1 và answer. |
| AC-3 | `test_workflow.py::test_one_failure_approved` | Workflow | Research và evaluate mỗi node có 2 operation ID, mỗi ID có `executions` bằng 1. Outcome `completed`. |
| AC-4 | `test_workflow.py::test_two_failures_approved` | Workflow | 3 operation ID cho research và 3 cho evaluate. Outcome `completed`. |
| AC-5 | `test_workflow.py::test_always_fail_stops_at_limit` | Workflow | Đúng 3 operation ID cho research. Outcome `retry_limit_reached`. Status chưa bao giờ hiển thị `waiting_for_approval`. Không có operation ID nào cho answer. |
| AC-6 | `test_workflow.py::test_rejected` | Workflow | Outcome `rejected`. Không có operation ID nào cho answer. |
| AC-7 | `test_static.py` | Unit | AST của `graph.py` và `workflow.py` không chứa `while True`. `MAX_RESEARCH_ATTEMPTS == 3` và `graph.py` dùng hằng số này. |
| AC-8 | `test_workflow.py::test_pause_survives_72_hours` | Tạm dừng dài | Sau `env.sleep(timedelta(hours=72))`, status là `awaiting_approval`. Phê duyệt sau đó cho outcome `completed`. |
| AC-9 | `test_workflow.py::test_pause_survives_worker_restart` | Workflow | Dừng worker trong lúc tạm dừng, khởi động worker mới, rồi phê duyệt. Outcome `completed`. Plan, research/1 và evaluate/1 có `calls` bằng 1. |
| AC-10 | `test_workflow.py::test_decision_refused_when_not_waiting` | Workflow | (a) Gọi `decide` trong lúc research đang chạy sẽ raise `WorkflowUpdateFailedError` kèm "not waiting", và status không đổi. Một lần phê duyệt sau đó tại điểm tạm dừng được chấp nhận. (b) `dsma approve` trên một lượt chạy đã hoàn tất, và trên một lượt chạy `retry_limit_reached`, thoát với mã 1 kèm `run is closed`. |
| AC-11 | `test_crash_recovery.py::test_crash_at_each_boundary` (tham số hóa) | Crash | Với mỗi operation ID trong kịch bản hai lần thất bại, crash tại `before_work`. `RunResult` cuối cùng giống hệt kết quả của một lượt chạy không bị gián đoạn ở mọi trường, trừ `run_id`. |
| AC-12 | Cùng test với AC-11 | Crash | Mọi operation ID đã hoàn tất trước khi crash có `calls` bằng 1. Mọi operation ID có `executions` bằng 1. |
| AC-13 | `test_crash_recovery.py::test_crash_after_work_reuses_operation_id` | Crash | Crash tại `after_work`. Operation ID đó có `calls` bằng 2 và `executions` bằng 1. |
| AC-14 | Mục "Crash the worker" trong README | Thủ công | `kill -9` trong lúc research, khởi động một worker, và lượt chạy hoàn tất. |
| AC-15 | `test_workflow.py::test_deterministic_output` và `test_mocks.py` | Unit và workflow | Hai lượt chạy với cùng input có plan, findings, score và final answer giống nhau. |
| AC-16 | `test_replay.py` | Replay | History của từng kịch bản replay mà không gặp lỗi nondeterminism (không tất định). |
| AC-17 | Job CI trên một bản checkout sạch | Tất cả | `pip install -e ".[dev]"` và `pytest` pass mà không cần API key. |

## Các thay đổi PRD được thực hiện cho thiết kế này

Thiết kế dẫn đến ba thay đổi về câu chữ trong [PRD.md](PRD.md). Không thay đổi nào làm thay đổi phạm vi.

1. **Phụ thuộc trong NFR-1.** Tích hợp chính thức là package riêng `temporalio-langgraph` (phiên bản 1.0.0, đã xác minh). Package này còn kéo theo `langchain-core` và `pydantic`. NFR-1 giờ cho phép `temporalio-langgraph` làm phụ thuộc runtime thứ ba.
2. **Truy cập mạng trong AC-17.** `WorkflowEnvironment` tải về binary của Temporal test server và dev server trong lần chạy test đầu tiên. AC-17 giờ cho phép lần tải về duy nhất đó.
3. **"Current step" (bước hiện tại) trong FR-13.** Status báo cáo node xong gần nhất, hoặc `awaiting_approval`. Thiết kế không thể báo cáo một node trong lúc nó đang chạy nếu không có thêm cơ chế báo hiệu từ phía activity, điều này làm tăng độ phức tạp mà lợi ích lại ít. FR-13 giờ định nghĩa bước hiện tại theo cách này.
