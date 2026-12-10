# Kiến trúc: Durable State Machine Agent

Đây là bản dịch tiếng Việt. Bản tiếng Anh [ARCHITECTURE.md](../ARCHITECTURE.md) là nguồn chuẩn (source of truth).

Tài liệu này giải thích agent được xây dựng như thế nào và vì sao. Nó trình bày các thành phần chính, nơi trạng thái được lưu, và cách một lượt chạy vượt qua được các lần crash (sự cố sập tiến trình) cũng như những lần tạm dừng kéo dài. [DESIGN.md](DESIGN.md) định nghĩa schema trạng thái, các interface và các test. [PRD.md](PRD.md) là nguồn chuẩn cho các yêu cầu.

## Tổng quan hệ thống

Mỗi lượt chạy (run) nghiên cứu là một LangGraph `StateGraph` chạy bên trong một lần thực thi workflow (workflow execution) của Temporal. Temporal ghi lại mọi bước đã hoàn thành vào event history (lịch sử sự kiện) của workflow. Khi một worker (tiến trình xử lý) chết, một worker khác sẽ replay (phát lại) lịch sử đó và tiếp tục từ bước đầu tiên chưa hoàn thành. Những bước đã hoàn thành sẽ không chạy lại.

Có bốn tiến trình tham gia:

| Tiến trình | Vai trò |
| --- | --- |
| `dsma` CLI | Khởi động các lượt chạy, đọc status (tình trạng) và kết quả, và gửi quyết định phê duyệt (approve) hoặc từ chối (reject). Nó là một Temporal client và thoát sau mỗi lệnh. |
| Temporal dev server | Lưu lịch sử workflow và các timer (bộ hẹn giờ), đồng thời phân phát task cho các worker. Đây là nơi lưu trữ bền vững duy nhất cho trạng thái của agent. |
| `dsma worker` | Chạy code workflow (graph và logic định tuyến của nó) và các activity (các side effect, tức tác động ra bên ngoài, được mock). Bạn có thể kill và khởi động lại nó bất cứ lúc nào. |
| Mock ledger (các file trong `.data/ledger/`) | Đóng vai thế giới bên ngoài. Các activity mock ghi lại các lần gọi và kết quả của chúng tại đây, để test có thể đếm số side effect qua nhiều tiến trình worker. |

```mermaid
flowchart LR
    user([Lập trình viên]) -->|start, status, approve, reject, result| cli[dsma CLI]
    cli -->|gRPC: start, query, update, result| server[(Temporal dev server<br/>event history, timer)]
    server <-->|task workflow và task activity| worker
    subgraph worker[Tiến trình dsma worker]
        direction TB
        wf[ResearchWorkflow<br/>tất định]
        graph[LangGraph StateGraph<br/>định tuyến và các node workflow]
        acts[Các node activity<br/>plan, research, evaluate, answer]
        wf --> graph
        graph -->|LangGraphPlugin lập lịch| acts
    end
    acts -->|idempotent theo operation ID| ledger[(Mock ledger<br/>.data/ledger/)]
    acts --> mocks[Các mock tất định<br/>planner, researcher, evaluator, answerer]
```

## Trách nhiệm của các thành phần

### LangGraph quản lý luồng điều khiển của agent

- **Node** chứa các bước: lập kế hoạch, nghiên cứu, đánh giá, yêu cầu phê duyệt, trả lời, và dừng khi chạm giới hạn.
- **Cạnh có điều kiện (conditional edge)** chứa mọi nhánh: retry (thử lại) bước nghiên cứu, xin phê duyệt, bỏ cuộc, phê duyệt hoặc từ chối.
- **Schema trạng thái** chứa dữ liệu của agent. Các node chỉ giao tiếp với nhau thông qua việc cập nhật trạng thái.
- **`interrupt()`** đánh dấu điểm mà graph cần một quyết định của con người.

LangGraph không đảm nhận việc lưu trữ bền vững (persistence), retry, timer hay khôi phục.

### Temporal quản lý tính bền vững (durability) và việc thực thi

- **Workflow** chạy graph, chờ quyết định của con người và trả lời các query (truy vấn) status. Code của nó là tất định (deterministic).
- **Activity** chạy mọi side effect. Mỗi node activity có một timeout (giới hạn thời gian) và một retry policy có giới hạn số lần.
- **Event history** là bản ghi bền vững của mọi kết quả activity và mọi message nhận được.
- **Worker** không giữ trạng thái (stateless). Bất kỳ worker nào cũng có thể tiếp tục bất kỳ lượt chạy nào bằng cách replay lịch sử của lượt chạy đó.
- **Update và query** cho phép CLI gửi quyết định và đọc status.

### Plugin chính thức kết nối hai bên

`temporalio-langgraph` (`LangGraphPlugin`) chạy mỗi node của graph dưới dạng một Temporal activity hoặc dưới dạng code workflow, tùy theo metadata `execute_in` của node. Workflow lấy graph theo tên bằng `temporalio.langgraph.graph("research")`. Dự án không tự viết bất kỳ code điều phối (orchestration) nào.

### Mock và ledger thay thế cho các dịch vụ bên ngoài

Các mock là hàm thuần (pure function), luôn trả về cùng một output cho cùng một input. Ledger (sổ ghi) là một thư mục chứa các file ghi lại các lần gọi và kết quả theo operation ID. Nó là hệ thống bên ngoài giả lập, không phải nơi lưu trữ của agent. Workflow không bao giờ đọc nó.

## Quyết định công nghệ và đánh đổi

| Quyết định | Lựa chọn | Lý do | Cái giá |
| --- | --- | --- | --- |
| Thực thi bền vững (durable execution) | Temporal, thông qua `LangGraphPlugin` | Tự động khôi phục, timer bền vững, và chờ nhiều ngày mà không cần code tự viết. Plugin là cách tích hợp được hỗ trợ chính thức. | Thêm một tiến trình server và các quy tắc của plugin (xem [Ràng buộc của plugin](#ràng-buộc-của-plugin)). |
| Luồng điều khiển của agent | LangGraph `StateGraph` | Node và cạnh được khai báo tường minh, đúng như [hiến chương dự án](../../constitution.md) yêu cầu. Người đọc có thể thấy mọi bước chuyển trong một file. | Thêm một framework thứ hai. Xem [Các phương án đã cân nhắc](#các-phương-án-đã-cân-nhắc). |
| Checkpointer của LangGraph | `InMemorySaver`, được tạo lại cho mỗi lần thực thi workflow | `interrupt()` cần một checkpointer. Temporal vốn đã làm cho lượt chạy bền vững. Tài liệu của plugin khuyến nghị cách thiết lập này. | Không có. Không có lớp persistence thứ hai. |
| Kênh truyền quyết định của con người | Temporal **Update**, kiểm tra trong handler, không phải trong validator | Một update có thể từ chối một quyết định và trả lỗi về CLI (AC-10). Một signal không thể trả về lỗi. Handler chỉ kiểm tra trạng thái sau khi workflow đã xử lý mọi sự kiện đang chờ. Xem [Các phát hiện từ đánh giá đối kháng](#các-phát-hiện-từ-đánh-giá-đối-kháng). | Một quyết định bị từ chối được ghi vào lịch sử dưới dạng một update thất bại. Bản ghi đó vô hại. |
| Vị trí của node phê duyệt | `execute_in="workflow"` | Node này không có side effect. Một node workflow tránh được một vòng gọi qua lại (round trip) tới activity và tránh được quy tắc chỉ một `interrupt()` cho mỗi activity của plugin. | Node phải luôn tất định. |
| Kiểu dữ liệu của trạng thái | `TypedDict` chỉ chứa giá trị JSON | Không cần payload converter tự viết. Giá trị đi qua ranh giới activity mà không bị biến đổi. | Không có kiểm tra hợp lệ các trường lúc runtime. Input chỉ được kiểm tra một lần, tại CLI. |
| Theo dõi status | Workflow đọc `astream(stream_mode="updates")` và giữ một snapshot status | Mỗi node hoàn thành sinh ra một cập nhật, có tính tất định, và được plugin mô tả trong tài liệu. | Status hiển thị node hoàn thành gần nhất, không phải node đang chạy. |
| Server cục bộ | Temporal CLI `temporal server start-dev --db-filename .data/temporal.db` | Chỉ một file binary. File SQLite giữ lại các lượt chạy qua những lần server khởi động lại, nên một lần tạm dừng kéo dài nhiều ngày vẫn còn nguyên sau khi máy reboot. | Lập trình viên phải cài Temporal CLI. |
| Bằng chứng về side effect | Ledger dạng file trong `.data/ledger/` | Các bộ đếm vẫn còn sau `kill -9`, nên test có thể chứng minh rằng công việc đã hoàn thành không chạy lại. | Thêm một ít code I/O file trong các mock. |

### Ràng buộc của plugin

README của plugin ghi lại các quy tắc sau, và thiết kế tuân theo từng quy tắc:

- Mọi node đều đặt `execute_in`. Các hàm định tuyến luôn chạy trong workflow, nên chúng phải tất định.
- Mọi node activity đều đặt `start_to_close_timeout`. Nếu thiếu, workflow task sẽ thất bại và lượt chạy cứ bị treo ở trạng thái mở.
- `retry_policy`, `TimeoutPolicy(idle_timeout=...)` và `CachePolicy(ttl=...)` của LangGraph bị từ chối. Retry chỉ dùng `RetryPolicy` của Temporal.
- Một lỗi mà LangGraph ném ra trong code workflow sẽ làm workflow task thất bại, nên task đó retry mãi mãi. Worker liệt kê `GraphRecursionError` trong `workflow_failure_exception_types`, để lỗi này làm lượt chạy thất bại thay vì retry mãi.
- ID của interrupt (điểm ngắt) thay đổi sau khi replay. Workflow chỉ giữ một interrupt đang chờ và tiếp tục nó bằng một giá trị đơn thuần, `Command(resume=decision)`.
- Graph nằm trong một module có thể import được, không nằm trong `__main__`. Module workflow chỉ import nó thông qua `workflow.unsafe.imports_passed_through()`.

## Mô hình bền vững và lưu trữ

**Event history của Temporal là bản ghi bền vững duy nhất của một lượt chạy.** Mọi thứ khác hoặc được dựng lại từ nó, hoặc là thế giới bên ngoài giả lập.

| Trạng thái | Nơi sở hữu | Bền vững? | Cách dựng lại |
| --- | --- | --- | --- |
| Input của lượt chạy (câu hỏi, kịch bản lỗi) | Sự kiện khởi động workflow | Có | Đọc từ lịch sử. |
| Kết quả của node activity (kế hoạch, nghiên cứu, đánh giá, câu trả lời) | Các sự kiện `ActivityTaskCompleted` | Có | Replay trả về kết quả đã ghi. Activity không chạy lại. |
| Kết quả của node workflow (phê duyệt, dừng khi chạm giới hạn) | Không lưu | Không cần | Replay chạy lại code tất định và nhận được cùng một kết quả. |
| Quyết định của con người | Sự kiện update được chấp nhận | Có | Replay chuyển lại đúng quyết định đó. |
| Checkpoint của LangGraph | `InMemorySaver` bên trong workflow | Không | Replay dựng lại chúng khi graph chạy lại. |
| Snapshot status phục vụ query | Các trường của instance workflow | Không | Replay dựng lại nó từ chính các cập nhật `astream` đó. |
| Bản ghi các lần gọi và thực thi của mock | Mock ledger | Có | Không dựng lại. Nó đóng vai thế giới bên ngoài và chỉ có test đọc nó. |

### Các điểm commit

Một bước được commit (chốt) khi Temporal ghi kết quả của nó vào lịch sử:

- Một **node activity** được commit khi server ghi `ActivityTaskCompleted`. Công việc mà activity thực hiện trước thời điểm đó có thể chạy lại.
- Một **node workflow** không có commit riêng. Nó là một hàm tất định của các input đã được commit, nên replay luôn đi tới cùng một kết quả.
- Một **quyết định của con người** được commit khi server chấp nhận update. CLI nhận kết quả sau thời điểm đó.

### Replay

Một worker nhận một lượt chạy mà không có trạng thái trong cache sẽ replay lịch sử của lượt chạy đó từ đầu. Workflow chạy lại graph. Mỗi node activity nhận kết quả đã ghi thay vì thực thi mới. Mỗi node workflow chạy lại code tất định của nó. Replay dừng tại bước đầu tiên chưa có kết quả được ghi, và việc thực thi bình thường tiếp tục từ đó.

Replay đòi hỏi code workflow phải tất định. Workflow không đọc đồng hồ, giá trị ngẫu nhiên, file hay biến môi trường. Run ID và execution ID được lấy từ `workflow.info()`. Các tùy chọn activity mà worker xây dựng từ biến môi trường không thuộc phạm vi quy tắc đó, vì chúng không phải là quyết định của workflow.

## Mô hình khôi phục sau sự cố

Temporal đảm bảo thực thi activity **ít nhất một lần (at-least-once)**. Một activity có thể chạy nhiều hơn một lần nếu worker chết trước khi kết quả của nó được ghi. Thiết kế không bao giờ khẳng định thực thi đúng một lần (exactly-once). Thay vào đó, nó đạt được hiệu quả tương đương đối với thế giới bên ngoài thông qua operation ID (mã định danh thao tác):

1. Mỗi node activity suy ra một operation ID ổn định từ trạng thái đã commit: `{execution_id}/{node}/{attempt}`. `execution_id` là Temporal run ID của lần thực thi workflow (`workflow.info().run_id`). Giá trị này giữ nguyên qua các lần retry và replay. Nó khác nhau giữa hai lượt chạy, kể cả khi chúng dùng lại cùng một workflow ID.
2. Mock ledger giữ kết quả đầu tiên được lưu cho mỗi operation ID. Các lần gọi sau với cùng ID sẽ trả về kết quả đã lưu đó và không thực hiện công việc mới.

Cơ chế khử trùng lặp này bao quát các lần retry chạy nối tiếp nhau, và đó chính là trường hợp xảy ra khi crash. Nếu hai lần thử chạy chồng lấn nhau thì cả hai đều có thể thực hiện công việc. Chồng lấn chỉ xảy ra khi một activity vẫn tiếp tục chạy sau khi đã hết timeout, mà các mock thì hoàn thành chỉ trong vài mili giây. Một dịch vụ bên ngoài thật cần có cơ chế khử trùng lặp nguyên tử (atomic) của riêng nó theo operation ID để xử lý trường hợp chồng lấn.

| Thời điểm crash | Lịch sử chứa gì | Điều gì xảy ra sau khi khởi động lại | Kết quả về side effect |
| --- | --- | --- | --- |
| Trước khi activity bắt đầu làm việc | Activity đã được lập lịch hoặc đã bắt đầu. Chưa có kết quả. | Temporal retry activity sau `start_to_close_timeout`. | Công việc chạy một lần, ở lần retry. |
| Trong khi activity chạy, sau khi làm xong việc và trước khi kết quả được ghi | Activity đã bắt đầu. Chưa có kết quả. | Temporal retry. Lần retry dùng cùng operation ID. Ledger trả về kết quả đã lưu. | Công việc chạy một lần. Activity được gọi hai lần. |
| Sau khi activity hoàn thành | `ActivityTaskCompleted` | Một worker mới replay kết quả và tiếp tục với node kế tiếp. | Activity đã hoàn thành không bị gọi lại. |
| Trong khi chờ phê duyệt | Đã tới interrupt. Chưa có quyết định. | Không có gì chạy. Lượt chạy chờ trong lịch sử và không chiếm worker nào. Bất kỳ worker nào về sau cũng có thể chấp nhận quyết định. | Không có. |
| Sau khi quyết định được chấp nhận | Update đã được ghi. | Replay chuyển lại đúng quyết định đó và tiếp tục tới `answer` hoặc tới điểm kết thúc. | `answer` chạy một lần. |

Các lỗi khác:

- **Một quyết định đến một worker không có trạng thái trong cache.** Trong một số ít trường hợp, update đến workflow trước kết quả activity cuối cùng. Khi đó handler thấy lượt chạy không ở trạng thái chờ, và nó từ chối quyết định. Lượt chạy vẫn tiếp tục chờ, và một quyết định được gửi lại sẽ được chấp nhận. Số liệu đo trên prototype (bản mẫu): 2 trên 40 quyết định bị từ chối khi tắt cache của worker, và 0 trên 80 với cache mặc định. Mọi lần gửi lại đều được chấp nhận.
- **Một activity dùng hết số lần retry.** Lượt chạy kết thúc với status Temporal `Failed` và một `ActivityError`. Một prototype đã xác nhận hành vi này. Các activity mock chỉ thất bại khi test chủ động chèn lỗi.
- **Một bug vượt qua giới hạn vòng lặp.** `recursion_limit` ném ra `GraphRecursionError`. Worker biến lỗi này thành một lượt chạy thất bại, chứ không phải một workflow task retry mãi mãi.
- **Temporal server khởi động lại.** Các lượt chạy vẫn còn nguyên vì dev server ghi dữ liệu vào `.data/temporal.db`. PRD không yêu cầu trường hợp này. Nó bảo vệ bản demo kéo dài nhiều ngày.

## Các phương án đã cân nhắc

Đây là những thiết kế chúng tôi đã dùng để thử thách đề xuất ban đầu. Hai phương án đơn giản hơn, và một phương án đáng tin cậy hơn kế hoạch ban đầu. Dự án áp dụng phương án đáng tin cậy hơn đó.

1. **Temporal không có LangGraph. Đơn giản hơn, và bị loại chỉ vì phạm vi dự án.** Một workflow với `for attempt in range(1, MAX_RESEARCH_ATTEMPTS + 1)`, bốn activity và `workflow.wait_condition()` đáp ứng mọi yêu cầu chức năng. Phương án này chỉ có một dependency, không có quy tắc plugin, không có `InMemorySaver` và không có giới hạn đệ quy. PRD yêu cầu LangGraph vì dự án nhằm dạy cách kết hợp hai công cụ này. Nếu bạn chỉ cần tính bền vững, hãy bắt đầu từ đây.
2. **LangGraph không có Temporal, dùng checkpointer SQLite. Dễ cài đặt hơn, nhưng kém tin cậy hơn.** Phương án này không cần server, nhưng không có gì khởi động lại một lượt chạy sau khi crash. Bạn sẽ phải viết một supervisor để tìm các thread bị treo, cộng thêm một dịch vụ timer cho những lần chờ dài. Đó thực chất là một orchestrator thứ hai, nên thiết kế này bị loại.
3. **Một cầu nối tự viết, trong đó workflow gọi activity trực tiếp và LangGraph chỉ lo định tuyến. Bị loại.** Luồng điều khiển sẽ nằm ở hai nơi. Plugin chính thức đã loại bỏ nhu cầu này.
4. **Dùng signal cho quyết định, như trong sample human-in-the-loop chính thức. Được thay bằng update.** Một signal không thể báo lại cho bên gửi rằng "lượt chạy này không chờ phê duyệt". Nếu gửi một query trước signal thì sẽ có race condition giữa hai lần gọi. Một update thì từ chối quyết định và trả lỗi về cho bên gửi. Lựa chọn này chính là cải tiến về độ tin cậy.
5. **Node phê duyệt dưới dạng activity, như trong sample chính thức. Đổi thành node workflow.** Node này không gọi ra hệ thống bên ngoài, nên dùng activity chỉ thêm một round trip và một retry policy mà không mang lại lợi ích gì.

## Các phát hiện từ đánh giá đối kháng

Ba reviewer độc lập đã xây dựng prototype của thiết kế này và cố gắng làm nó hỏng. Mỗi phát hiện dưới đây đều được tái hiện bằng một lượt chạy thực tế, và thiết kế đã được thay đổi để khắc phục.

| Phát hiện | Bằng chứng | Thay đổi |
| --- | --- | --- |
| Một **validator** (bộ kiểm tra) của update có thể từ chối một quyết định hợp lệ. SDK chạy các update trước kết quả activity trong cùng một activation, nên validator đọc trạng thái từ trước lần `evaluate` cuối cùng. Một lần validator từ chối không để lại dấu vết nào trong lịch sử, nên mọi lần gửi lại cũng bị từ chối. | 4 đến 21 trên 40 đến 60 lượt chạy bị từ chối trên một worker không có cache | Handler trước tiên chạy `await workflow.wait_condition(lambda: True)`, để coroutine chính xử lý activation. Sau đó nó mới kiểm tra trạng thái. Quyết định gửi quá sớm vẫn bị từ chối. Một quyết định hợp lệ được chấp nhận trong 80 trên 80 lượt chạy với cache mặc định. |
| Operation ID tạo từ workflow ID đã trả về **kết quả của một lượt chạy cũ** sau khi ID được dùng lại. Dev server xóa các lượt chạy đã đóng sau một ngày, còn ledger tồn tại lâu hơn thế. | Lượt chạy 2 ("How do penguins sleep?") trả về câu trả lời của lượt chạy 1 | Operation ID dùng execution ID. |
| `executions` đếm các kết quả đã lưu, nên nó **không thể vượt quá 1**. Test không thể phát hiện công việc bị chạy lặp lại. | Assertion của AC-13 vẫn pass khi đã gỡ bỏ cơ chế khử trùng lặp | Ledger ghi nhận một lần thực thi mỗi khi `work()` bắt đầu. |
| Một quyết định gửi tới một **lượt chạy đã đóng** sẽ ném ra `RPCError`, chứ không phải lỗi của update. | `workflow execution already completed`, và `update ... not found` | CLI kiểm tra trạng thái của lượt chạy trước, và báo một lượt chạy đã đóng là bị từ chối. |
| Server time-skipping kết hợp với việc khởi động lại worker đã **làm mất update** khi dùng cache mặc định. | `WorkflowUpdateRPCTimeoutOrCancelledError` sau một lần khởi động lại | Các test về quyết định dùng dev server. Server time-skipping chỉ được dùng cho test 72 giờ. |
