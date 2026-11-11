# Kịch bản thảo luận và bàn giao T18

Thời lượng dự kiến 5–7 phút. Người tham gia gồm người phụ trách T18, T08, T16/T13 và T25. Buổi trao đổi cần chốt nguồn danh tính, metadata phiên bản và cách gửi lại sự kiện khi nối app chung.

## Tin nhắn mở đầu gửi nhóm

> Mình đã đưa module T18 lên nhánh `feat/t18-reading-sessions`. Module lưu và khôi phục tiến độ đọc, lịch sử hỏi đáp, feedback, quiz, mức hỗ trợ và chế độ thử nghiệm. Mình muốn trao đổi với các bạn phụ trách T08, T16/T13 và T25 để chốt user/session ID, phiên bản generation và cơ chế gửi lại sự kiện. Các bạn xem contract cùng mình rồi xác nhận điểm nối của phần mình nhé.

Nhánh bàn giao và tài liệu contract có thể mở trong buổi họp. [Nhánh T18](https://github.com/mkdayyyy/adaptive-reading-assistant/tree/feat/t18-reading-sessions) · [Contract](CONTRACT.md)

## 1. Giới thiệu kết quả trong khoảng một phút

> T18 dùng FastAPI và SQLite, có API tạo phiên, lưu sự kiện, khôi phục phiên và xuất log. Một phiên giữ tài liệu đang đọc, trang, mức hỗ trợ và chế độ thử nghiệm. Mỗi câu hỏi giữ request, response, citation, query ID, generation ID và mức thực tế của câu trả lời. Khi người dùng đổi mức sau đó, lịch sử vẫn giữ được mức đã dùng trước đó.
>
> Kết quả hiện có là 41 kiểm thử backend/upload/phiên đọc đạt và 11 ca tích hợp T16/T11 đạt. Trong kiểm thử tích hợp, mã API, pipeline, xử lý PDF, truy xuất và validation T13 đều chạy. Embedding và HTTP gọi mô hình dùng test double. Snapshot sau khi mở lại ứng dụng khớp hoàn toàn với snapshot trước khi đóng.

## 2. Trình bày bằng chứng trong khoảng hai phút

Chạy từ thư mục gốc repo sau khi cài `requirements-dev.txt`.

```powershell
.venv\Scripts\python -m reading_sessions --database data/t18-demo.sqlite --port 3018
```

Mở Swagger ở `http://127.0.0.1:3018/docs` để giới thiệu API. Dùng `X-User-ID` khi gọi các endpoint phiên đọc. Mẫu request có trong `session-flow.json`. [Mẫu sự kiện](../../contracts/t18/examples/session-flow.json)

Trình bày bằng chứng theo thứ tự sau.

| Thao tác trình bày | Nội dung cần chỉ ra |
| --- | --- |
| Mở `before-restart.json` và `after-restart.json` | Cùng tài liệu, trang 2, mức phiên M2, chế độ adaptive, 6 lượt hỏi, 1 feedback, 1 quiz |
| Mở câu hỏi đầu tiên trong snapshot | Câu trả lời giữ mức M1 trong khi mức hiện tại của phiên là M2 |
| Mở `logs.jsonl` hoặc `logs.csv` | Có user/session/query/event IDs, thời điểm, phiên bản, 12 sự kiện và 13 lần gửi |
| Tìm dòng có `outcome = replayed` | Một lượt gửi lại được ghi nhận, sự kiện nghiệp vụ được áp dụng một lần |
| Mở `integration.json` | Ca upload → xử lý → index → hỏi → lưu trang → đóng/mở lại phiên đã đạt |

Các tệp trên nằm trong thư mục bằng chứng. [Trước khi đóng](evidence/before-restart.json) · [Sau khi mở lại](evidence/after-restart.json) · [CSV](evidence/logs.csv) · [JSONL](evidence/logs.jsonl) · [Tích hợp](evidence/integration.json)

Để chạy lại trên checkout T18, chuẩn bị source T11 trong một worktree rồi gọi verifier với source T16 của checkout hiện tại.

```powershell
git fetch origin
git worktree add --detach tmp/t18-t11-source 8ca1b016851994312bd17972a6617f1d3a173438
.venv\Scripts\python scripts/verify-t18.py
.venv\Scripts\python scripts/build-t18-contracts.py --check
.venv\Scripts\python scripts/verify-t18-integration.py --t16-source . --t11-source tmp/t18-t11-source
```

Verifier kiểm tra hash source T16/T11 theo manifest và tạo PDF/index thử trong thư mục tạm. Các đường dẫn worktree đã tồn tại có thể truyền trực tiếp qua tham số. [Manifest đầu vào](../../contracts/t18/upstream/manifest.json)

## 3. Trao đổi với T08 và T25 về danh tính

> T18 đang nhận `X-User-ID` và `session_id` ổn định. T08/T25 xác nhận giúp nguồn user ID khi người dùng đăng nhập hoặc tham gia thử nghiệm là gì? Khi reload hoặc mở lại trình duyệt, T25 sẽ giữ và chọn lại session ID bằng cách nào?

Đề xuất để nhóm xem xét là dùng mã người dùng hoặc mã người tham gia do luồng danh tính cung cấp. T25 lưu session ID của phiên đang đọc và dùng ID đó để gọi restore. Nhóm cần xác nhận hành vi khi cùng người dùng có nhiều phiên.

Ghi lại người phụ trách cung cấp ID, nơi lưu session ID và quy tắc chọn phiên mở lại sau khi các bạn trả lời.

## 4. Trao đổi với T16/T13 về phiên bản sinh câu trả lời

> T18 lưu `generation_id` từ response và ba trường phiên bản pipeline/model/prompt trong envelope sự kiện. Hiện T16 trả generation ID, còn các phiên bản nằm ở config và raw logs. T16/T13 thống nhất giúp cách bàn giao ba giá trị này cho T25 được không? Với model, nhóm cần chốt cách phân biệt model cấu hình và phiên bản thực tế provider trả về.

Đề xuất để nhóm xem xét là pipeline gắn metadata phiên bản vào kết quả hoặc context mà T25 nhận được. T25 giữ metadata của lượt hỏi đó đến khi lưu xong vào T18. Cách này hỗ trợ đối chiếu một câu trả lời dù người dùng đã đổi mức hoặc chế độ trong lúc chờ.

Ghi lại tên trường, nguồn giá trị, phiên bản contract và người thực hiện sau khi nhóm chốt.

## 5. Trao đổi với T25 về gửi lại khi lỗi mạng

> T18 nhận diện gửi lại bằng `event_id` và nội dung sự kiện. T25 có thể giữ nguyên envelope trong hàng đợi đến khi nhận receipt không? Khi timeout lưu sự kiện, mình đề xuất gửi lại đúng event đó. Nếu mất response của chính lần gọi T16, chúng ta cần thống nhất cách tương quan hoặc tra cứu lượt hỏi để tránh tạo thêm một lượt generation ngoài ý định của người dùng.

Chỉ vào bốn ID trong contract để thống nhất cách dùng.

| ID | Ý nghĩa |
| --- | --- |
| `query_id` | Một lượt hỏi T16, dùng để nối response, lỗi và feedback |
| `event_id` | Một thao tác lưu T18, giữ nguyên trong các lần gửi lại |
| `request_id` | ID request từ phía gọi, được giữ trong audit |
| `attempt_id` | ID mới do T18 tạo cho mỗi lần server nhận request |

Nhóm cũng cần xác nhận T25 xử lý `409 REVISION_CONFLICT` bằng cách đọc lại snapshot trước khi quyết định thao tác tiếp theo. [Quy tắc gửi lại và xung đột](CONTRACT.md)

## 6. Chốt buổi trao đổi

> Nhờ từng bạn xác nhận phần điểm nối của mình. Mình sẽ cập nhật contract T18 theo kết luận đã thống nhất và gửi lại link commit để nhóm đối chiếu. T25 sẽ dùng snapshot và receipt để nối việc lưu/khôi phục vào giao diện đọc.

Điền bảng này theo kết luận thực tế của nhóm.

| Nội dung | Người xác nhận | Kết luận và đầu việc tiếp theo | Link hoặc ngày xác nhận |
| --- | --- | --- | --- |
| Nguồn user ID và chọn phiên mở lại | T08/T25 | Chờ trao đổi | |
| Pipeline/model/prompt version | T16/T13/T25 | Chờ trao đổi | |
| Hàng đợi sự kiện và retry | T25/T18 | Chờ trao đổi | |
| Tương quan lượt hỏi khi mất response T16 | T16/T25 | Chờ trao đổi | |

Sau buổi họp, gửi tóm tắt các quyết định, người thực hiện và link contract đã cập nhật vào nhóm. Giữ phản hồi của thành viên cùng biên bản để thể hiện quá trình phối hợp khi bàn giao.
