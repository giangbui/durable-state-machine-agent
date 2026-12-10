# Yêu cầu sản phẩm: Durable State Machine Agent

> Đây là bản dịch tiếng Việt. Bản tiếng Anh, [PRD.md](../PRD.md), là nguồn chuẩn (source of truth).

| Trường | Giá trị |
| --- | --- |
| Trạng thái | Bản nháp |
| Phiên bản | 0.1 |
| Ngày | 2026-12-08 |
| Nguyên tắc | [constitution.md](../../constitution.md) |

## 1. Mô tả vấn đề

Phần lớn các ví dụ về agent chạy trong một tiến trình duy nhất và giữ trạng thái trong bộ nhớ. Chỉ cần một lần crash (sập), một lần deploy, hoặc một khoảng chờ dài để con người phản hồi là lượt chạy (run) bị mất. Khi đó lập trình viên phải chạy lại từ đầu và lặp lại những phần việc đã thành công, kể cả các tác dụng phụ (side effect).

Các engine thực thi bền vững (durable execution) như Temporal giải quyết vấn đề này, còn các framework dạng graph như LangGraph giúp luồng điều khiển của agent trở nên tường minh. Tuy vậy, có rất ít ví dụ nhỏ kết hợp cả hai ở dạng mà lập trình viên có thể chạy trên laptop, cố tình làm hỏng, rồi quan sát nó tự phục hồi.

## 2. Mục tiêu sản phẩm

Cung cấp một research agent (agent nghiên cứu) tối giản, chạy được, minh họa cách thực thi agent theo graph một cách bền vững với LangGraph và Temporal. Lập trình viên có thể:

- Theo dõi agent qua từng bước tường minh và có giới hạn.
- Kill tiến trình worker ở bất kỳ thời điểm nào và quan sát lượt chạy tiếp tục mà không lặp lại phần việc đã hoàn thành.
- Để lượt chạy chờ con người phê duyệt trong nhiều ngày rồi mới hoàn tất nó.

Ví dụ này dùng các mock (giả lập) tất định (deterministic). Nó không cần API key và không cần dịch vụ mạng nào ngoài một Temporal server chạy cục bộ.

## 3. Người dùng mục tiêu

| Người dùng | Nhu cầu |
| --- | --- |
| Kỹ sư backend và kỹ sư AI đang đánh giá thực thi bền vững cho agent | Một tài liệu tham khảo nhỏ, trung thực, cho thấy việc phục hồi sau crash và các lần tạm dừng dài hoạt động trọn vẹn từ đầu đến cuối. |
| Người học đang tìm hiểu LangGraph hoặc Temporal | Code dễ đọc, với một ví dụ rõ ràng cho mỗi khái niệm. |
| Người đóng góp | Một môi trường cài đặt tái lập được và các test chứng minh từng cam kết. |

## 4. Phạm vi MVP

- Một CLI để bắt đầu một lượt nghiên cứu, hiển thị trạng thái của nó, và gửi quyết định phê duyệt hoặc từ chối.
- Một graph LangGraph với các bước: plan (lập kế hoạch), research (nghiên cứu), evaluate (đánh giá), request approval (yêu cầu phê duyệt) và answer (trả lời).
- Một Temporal workflow chạy graph một cách bền vững, và các Temporal activity thực hiện toàn bộ tác dụng phụ giả lập.
- Các thành phần mock tất định cho planner, researcher, evaluator và answer generator.
- Một vòng lặp nghiên cứu có điều kiện, với giới hạn cứng là ba lần thử.
- Một lần tạm dừng bền vững để chờ con người phê duyệt, tồn tại được ít nhất ba ngày và qua các lần khởi động lại worker.
- Tự động phục hồi sau khi worker crash, không lặp lại phần việc đã hoàn thành.
- Các test pytest tự động cho mọi tiêu chí chấp nhận.

## 5. Ngoài phạm vi

- Nhà cung cấp LLM thật, tìm kiếm web, hoặc bất kỳ API bên ngoài nào.
- Giao diện web, REST API, hoặc xác thực.
- Hỗ trợ nhiều người dùng, vai trò phê duyệt, hoặc kiểm soát truy cập.
- Triển khai production, Temporal Cloud, Kubernetes, hoặc các stack observability.
- Hạn chót phê duyệt, nhắc nhở, hoặc escalation (chuyển cấp xử lý).
- Chỉnh sửa kế hoạch nghiên cứu hoặc kết quả trong lúc phê duyệt.
- Lưu trữ bền vững bên ngoài Temporal, chẳng hạn một cơ sở dữ liệu riêng.

## 6. User story

| ID | Story |
| --- | --- |
| US-1 | Là lập trình viên, tôi muốn bắt đầu một lượt nghiên cứu từ CLI bằng một lệnh duy nhất, để có thể thử agent mà không cần cài đặt gì ngoài một Temporal server cục bộ. |
| US-2 | Là lập trình viên, tôi muốn thấy từng bước và trạng thái hiện tại của một lượt chạy, để có thể theo dõi graph. |
| US-3 | Là lập trình viên, tôi muốn agent nghiên cứu lại khi chất lượng quá thấp và dừng sau ba lần thử, để có thể thấy một vòng lặp có giới hạn. |
| US-4 | Là người duyệt, tôi muốn phê duyệt hoặc từ chối kết quả trước khi agent viết câu trả lời cuối cùng, để con người kiểm soát kết quả đầu ra. |
| US-5 | Là người duyệt, tôi muốn phản hồi nhiều ngày sau khi có yêu cầu, để lượt chạy không đòi hỏi tôi phải có mặt. |
| US-6 | Là lập trình viên, tôi muốn kill worker giữa chừng rồi khởi động lại, để có thể thấy lượt chạy tiếp tục mà không lặp lại phần việc nào. |
| US-7 | Là người học, tôi muốn đầu ra tất định, để lượt chạy của tôi khớp với tài liệu và các test. |

## 7. Yêu cầu chức năng

| ID | Yêu cầu |
| --- | --- |
| FR-1 | CLI nhận một câu hỏi nghiên cứu và bắt đầu một lượt chạy bền vững cho câu hỏi đó. CLI in ra một run ID. |
| FR-2 | Agent tạo một kế hoạch nghiên cứu giả lập từ câu hỏi. |
| FR-3 | Agent thực hiện nghiên cứu giả lập theo kế hoạch. |
| FR-4 | Agent đánh giá từng kết quả nghiên cứu và ghi lại một điểm chất lượng cùng một kết luận (verdict) đạt hoặc không đạt. |
| FR-5 | Khi kết luận là không đạt và số lần nghiên cứu đã chạy ít hơn ba, agent nghiên cứu lại. Khi kết luận là đạt, agent chuyển sang bước phê duyệt. |
| FR-6 | Agent chạy nghiên cứu tối đa ba lần cho mỗi lượt chạy. Luồng điều khiển của agent không chứa vòng lặp không giới hạn nào. |
| FR-7 | Sau một lần đánh giá đạt, lượt chạy tạm dừng và chờ quyết định của con người. CLI có thể gửi quyết định phê duyệt hoặc từ chối theo run ID. |
| FR-8 | Một lượt chạy đang tạm dừng vẫn nhận quyết định ít nhất ba ngày sau khi bắt đầu tạm dừng. Việc tạm dừng không tiêu tốn thời gian của tiến trình worker. |
| FR-9 | Khi một tiến trình worker crash, lượt chạy tự động tiếp tục sau khi có worker sẵn sàng trở lại. Người dùng không cần làm gì ngoài việc khởi động một worker. |
| FR-10 | Quá trình phục hồi giữ lại toàn bộ trạng thái đã được ghi nhận (commit). Quá trình phục hồi không chạy lại bất kỳ bước nào đã hoàn thành. |
| FR-11 | Sau khi được phê duyệt, agent tạo câu trả lời cuối cùng từ kết quả đã được phê duyệt và kết thúc lượt chạy với trạng thái `completed`. |
| FR-12 | Sau khi bị từ chối, lượt chạy kết thúc với trạng thái `rejected` và không có câu trả lời cuối cùng. Khi lần thử thứ ba không đạt đánh giá, lượt chạy kết thúc với trạng thái `retry_limit_reached`, không có yêu cầu phê duyệt và không có câu trả lời cuối cùng. |
| FR-13 | CLI hiển thị trạng thái của một lượt chạy theo run ID: bước hiện tại, số lần thử, kết luận gần nhất, và kết quả cuối cùng khi lượt chạy đã kết thúc. Bước hiện tại là bước vừa hoàn thành gần nhất, hoặc `awaiting_approval` khi lượt chạy đang chờ quyết định. |
| FR-14 | Các thành phần mock cho cùng một đầu ra với cùng một đầu vào. Lập trình viên có thể chọn một kịch bản mock quy định số lần đánh giá không đạt trước khi có một lần đạt: không lần, một lần, hai lần, hoặc luôn luôn không đạt. |

## 8. Yêu cầu phi chức năng

| ID | Yêu cầu |
| --- | --- |
| NFR-1 | Dự án dùng Python 3.12, LangGraph và Temporal. Các dependency lúc chạy chỉ giới hạn ở `langgraph`, `temporalio` và `temporalio-langgraph` (bản tích hợp chính thức), cộng với các dependency của chính chúng và thư viện chuẩn của Python. |
| NFR-2 | Hạ tầng duy nhất là một Temporal development server chạy cục bộ. Dự án không cần API key. |
| NFR-3 | Code của Temporal workflow là tất định. Code workflow không trực tiếp đọc đồng hồ, giá trị ngẫu nhiên, file, hay tài nguyên mạng nào. |
| NFR-4 | Mọi tác dụng phụ, kể cả các lời gọi LLM giả lập và nghiên cứu giả lập, đều chạy trong Temporal activity hoặc trong các adapter tách biệt do activity gọi. |
| NFR-5 | Mọi activity có thể chạy nhiều hơn một lần đều dùng một operation ID (mã thao tác) ổn định, và các dịch vụ mock khử trùng lặp theo ID đó. |
| NFR-6 | Số lần retry (thử lại) có giới hạn. Mỗi activity có một retry policy tường minh với số lần thử tối đa. |
| NFR-7 | Trạng thái bền vững được ghi nhận tại ranh giới giữa các node. Mỗi node của graph tương ứng với một bước mà Temporal ghi nhận là đã hoàn thành. |
| NFR-8 | Các test chạy bằng `pytest` và không cần truy cập mạng bên ngoài. Các test cần Temporal dùng môi trường test của Temporal Python SDK. |
| NFR-9 | Toàn bộ code, comment, đầu ra CLI và tài liệu đều bằng tiếng Anh. |
| NFR-10 | README giải thích cách chạy demo, làm crash worker, và tiếp tục một lượt chạy đang tạm dừng. |

## 9. Tiêu chí chấp nhận

Mỗi tiêu chí là một test pytest tự động, trừ khi tiêu chí đó nói khác. "Số lần thực thi" là số lần một dịch vụ mock đã thực hiện công việc cho một operation ID, do chính dịch vụ mock ghi lại chứ không phải workflow.

### Happy path và rẽ nhánh

| ID | Bao phủ | Tiêu chí |
| --- | --- | --- |
| AC-1 | FR-1, FR-13 | Bắt đầu một lượt chạy từ CLI sẽ in ra một run ID. Một truy vấn trạng thái với ID đó trả về bước hiện tại trong vòng 5 giây. |
| AC-2 | FR-2 đến FR-5, FR-11 | Trong kịch bản không lần thất bại, tiếp theo là một lần phê duyệt, lượt chạy kết thúc với trạng thái `completed`. Các bước plan, research, evaluate và answer mỗi bước có số lần thực thi đúng bằng 1. |
| AC-3 | FR-5 | Trong kịch bản một lần thất bại, tiếp theo là một lần phê duyệt, research và evaluate mỗi bước có số lần thực thi là 2, và lượt chạy kết thúc với trạng thái `completed`. |
| AC-4 | FR-5 | Trong kịch bản hai lần thất bại, tiếp theo là một lần phê duyệt, research và evaluate mỗi bước có số lần thực thi là 3, và lượt chạy kết thúc với trạng thái `completed`. |

### Vòng lặp có giới hạn và kết thúc êm

| ID | Bao phủ | Tiêu chí |
| --- | --- | --- |
| AC-5 | FR-6, FR-12 | Trong kịch bản luôn thất bại, research có số lần thực thi đúng bằng 3. Lượt chạy kết thúc với trạng thái `retry_limit_reached`. Không có yêu cầu phê duyệt nào được tạo, và answer có số lần thực thi là 0. |
| AC-6 | FR-12 | Trong kịch bản không lần thất bại, tiếp theo là một lần từ chối, lượt chạy kết thúc với trạng thái `rejected`, và answer có số lần thực thi là 0. |
| AC-7 | FR-6 | Kiểm tra tĩnh code luồng điều khiển của agent không tìm thấy vòng lặp `while True` nào. Graph định nghĩa giới hạn vòng lặp bằng một hằng số có tên, với giá trị 3. |

### Tạm dừng bền vững

| ID | Bao phủ | Tiêu chí |
| --- | --- | --- |
| AC-8 | FR-7, FR-8 | Dùng môi trường test time-skipping (tua nhanh thời gian) của Temporal, một lượt chạy đang tạm dừng được tua thêm 72 giờ vẫn ở bước chờ phê duyệt. Sau đó một lần phê duyệt kết thúc lượt chạy với trạng thái `completed`. |
| AC-9 | FR-8, FR-9 | Một lượt chạy đang tạm dừng vẫn tồn tại qua một lần tắt worker trong lúc tạm dừng. Sau khi một worker mới khởi động, một lần phê duyệt kết thúc lượt chạy với trạng thái `completed`. Plan, research và evaluate mỗi bước vẫn giữ số lần thực thi là 1. |
| AC-10 | FR-7 | Một quyết định phê duyệt hoặc từ chối gửi tới một lượt chạy không ở trạng thái chờ phê duyệt sẽ bị từ chối kèm một thông báo lỗi rõ ràng. Trạng thái của lượt chạy không thay đổi. |

### Phục hồi sau crash và bảo toàn phần việc đã hoàn thành

| ID | Bao phủ | Tiêu chí |
| --- | --- | --- |
| AC-11 | FR-9, FR-10 | Với mỗi ranh giới bước (sau plan, sau mỗi lần research và sau mỗi lần evaluate), test dừng worker khi bước đó hoàn thành rồi khởi động một worker mới. Trong mọi trường hợp, lượt chạy đạt cùng trạng thái cuối cùng như một lượt chạy không bị gián đoạn với cùng kịch bản và cùng quyết định. |
| AC-12 | FR-10, NFR-5 | Trong mọi trường hợp của AC-11, mỗi bước đã hoàn thành giữ số lần thực thi là 1 cho mỗi lần thử. Lượt chạy được phục hồi tạo ra đầu ra cuối cùng giống hệt đầu ra của một lượt chạy không bị gián đoạn. |
| AC-13 | FR-10, NFR-5 | Khi worker dừng trong lúc một activity đang chạy, và dịch vụ mock đã thực hiện xong công việc, activity được retry sẽ dùng lại cùng operation ID. Số lần thực thi cho operation ID đó vẫn là 1. |
| AC-14 | FR-9 | Demo thủ công, được mô tả trong README: chạy `kill -9` trên tiến trình worker trong lúc research, rồi khởi động lại một worker. Lượt chạy hoàn tất mà không cần khởi động lại lượt chạy một cách thủ công. |

### Tính tất định và cài đặt

| ID | Bao phủ | Tiêu chí |
| --- | --- | --- |
| AC-15 | FR-14, NFR-3 | Hai lượt chạy với cùng câu hỏi và cùng kịch bản tạo ra kế hoạch, kết quả, điểm số và câu trả lời cuối cùng giống hệt nhau. |
| AC-16 | NFR-3 | Các test replay (phát lại) của Temporal phát lại các history đã ghi cho từng kịch bản mà không gặp lỗi nondeterminism (không tất định). |
| AC-17 | NFR-1, NFR-2, NFR-8 | Trên một bản checkout sạch, chạy `pip install -e ".[dev]"` rồi `pytest` sẽ pass mà không cần API key. Truy cập mạng duy nhất ngoài localhost là lần tải một lần các binary của Temporal test server và dev server ở lần chạy test đầu tiên. |

## 10. Định nghĩa hoàn thành

MVP được coi là hoàn thành khi tất cả các điều kiện sau đều đúng:

- AC-1 đến AC-17 đều pass. AC-1 đến AC-13 và AC-15 đến AC-17 là các test tự động chạy bằng `pytest`.
- Mỗi yêu cầu chức năng tương ứng với ít nhất một tiêu chí chấp nhận.
- Dự án tuân thủ mọi quy tắc trong [constitution.md](../../constitution.md).
- README bao gồm phần cài đặt, demo, demo crash (AC-14) và việc tạm dừng chờ phê duyệt.
- README mô tả từng giới hạn vòng lặp và điều kiện kết thúc của nó.
- Repository không chứa API key, secret, hay dependency nào nằm ngoài NFR-1.
- Toàn bộ code và tài liệu đều bằng tiếng Anh.
