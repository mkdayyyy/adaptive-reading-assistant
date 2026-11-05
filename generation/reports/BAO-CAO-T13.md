# T13 — Generation M1 có dẫn nguồn

Module nhận context/source IDs từ T09, gọi Gemini rồi kiểm tra output bằng Pydantic. T13 bàn giao callable, wheel, prompt/config, schema và raw responses. Backend/API/UI được triển khai riêng trong T16.

## Phần đã làm

- M1 có 2–3 câu khi trả lời được; thiếu căn cứ có citations rỗng.
- Kiểm tra context theo source catalog, kiểm tra ID và quote nguyên văn. File/trang/tọa độ lấy từ metadata.
- Hỗ trợ HCI, DSA, context collection và chọn text trong một source.
- Sai JSON/schema/ID/quote được repair tối đa một lần; vẫn sai thì ném lỗi và không tạo result hợp lệ.
- Lưu request không key, raw response, prompt/config/hash và validation theo từng generation ID.

## Kiểm chứng

| Hạng mục | Kết quả |
| --- | --- |
| Kiểm thử offline của T13 | 21/21 đạt |
| Bộ ca generation | 20 dev + 2 chọn đoạn + 1 collection + 1 context rỗng + 1 câu hỏi thêm |
| Ca gọi Gemini | 24 |
| Context rỗng | 1, trả trực tiếp và không gọi model |
| Output cuối qua schema/ID/quote | 25/25 |
| Trạng thái | 16 answered, 9 insufficient_evidence |
| Repair thật | 1 lượt, DEV-06, thành công |
| API trong đợt generation | 25 lượt generation gồm repair, 5 lượt embedding câu hỏi |
| Xác minh lại raw response | Đạt, 0 lượt mạng |

Model của đợt hoàn tất là gemini-3.5-flash-lite, temperature 0. Giữ nguyên timestamp và bằng chứng của đợt t13-dev-v3. Đây không phải lần gọi lại API vào ngày đóng gói.

16 ca dùng context retrieve thật đã lưu của T09.b; 4 câu thiếu căn cứ và câu hỏi thêm có truy xuất mới. Gold/reference answers chỉ dùng tại máy. Không đọc holdout. Số output hợp lệ không phải tỷ lệ đúng nội dung.

DEV-04/05/07 thiếu nguồn cần thiết trong retrieve; DEV-06 thiếu long-term memory. Module trả thiếu căn cứ cho các ca này. DEV-06 ban đầu trả citation cùng status thiếu căn cứ; validator chặn và repair bỏ citation.

## Bàn giao và giới hạn

Source ở generation/, response mẫu và quote ở reports/generation-outputs.md. Các schema ở schemas/. Wheel có prompt trong package và được bàn giao cho T16 dùng như dependency; T16 không cần chép source T13 vào task của mình.

DEV-15 cần đề nghị dữ liệu đo cá nhân rõ hơn. DEV-19 thiếu giải thích tìm min và chưa trích công thức cho hệ số được nêu. Một số câu M1 lặp ý. Nhận xét nội dung là đối chiếu bằng trợ lý, chưa có review độc lập.

Selection nhận một source; bbox là vùng source, chưa phải vùng riêng từng quote. Kiểm tra quote không tự chứng minh mọi ý trong đáp án đúng. Chưa có kiểm thử tải/quota nhiều tiến trình. M2/M3 thuộc T17.

Các lượt generation cũ gặp 503 được giữ trong thư mục evaluation riêng; không tính vào kết quả đợt hoàn tất. Gói bàn giao hiện tại không khẳng định đã giao đúng hạn 30/10 hoặc 02/11.
