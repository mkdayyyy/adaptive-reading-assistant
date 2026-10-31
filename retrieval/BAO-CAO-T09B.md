# Báo cáo T09.b — Truy xuất và đánh giá HCI/DSA

**Trạng thái:** Hoàn thành index HCI/DSA, callable và phép đo 16 câu dev; mục tiêu nội bộ Hit@5 ≥14/16 **chưa đạt**. Kết quả thật là **13/16 (81,25%)**; các lỗi còn lại được bàn giao cùng code.

## Phạm vi và kết quả

| Hạng mục | Kết quả thực tế |
| --- | --- |
| Nguồn | T04 1.1.0, 2 PDF/56 trang: The Human và DSA Elementary Sorts |
| Chunks | 148 đoạn: 63 ứng viên độc lập, 85 đoạn chỉ dùng cùng ngữ cảnh |
| Index | HCI 41 vector tái sử dụng nguyên bản T09.a; DSA 22 vector mới, 3072 chiều/vector |
| API trong đợt b | 22 lượt embedding DSA + 16 lượt embedding câu hỏi, thành công; không có lượt lỗi/retry |
| Dev | T02 v0.2.0; 13 HCI + 3 DSA đủ căn cứ; 4 câu thiếu căn cứ không đưa vào mẫu số |
| Hit@5 trong tài liệu được chọn | **13/16 (81,25%)**, HCI 10/13, DSA 3/3 |
| Đủ mọi bằng chứng chuẩn | **12/16 (75%)**, HCI 9/13, DSA 3/3 |
| Tìm trên cả collection | Cũng đạt Hit@5 13/16, đủ bằng chứng 12/16 |
| Kiểm tra offline | 27/27 đạt, gồm collection, chặn sai tài liệu/path và chấm quote qua nhiều chunk |
| Phát lại | 63 vector khớp raw response; 16 câu trong hai phạm vi có top 5/điểm chấm giống bản gốc; không có API key, 0 lượt mạng |

Kết quả được đo một lần trên cấu hình baseline; không đổi eligibility, thêm reranker hoặc chọn lại câu hỏi sau khi thấy điểm. HCI vẫn dùng model/template/vector của T09.a, chỉ bổ sung index DSA. Holdout không được đọc, gửi đến API hoặc dùng để điều chỉnh.

## Quy tắc đo

Plan/gold mapping được chốt trước khi chạy, có checksum dev và collection. Mỗi câu hỏi tạo một embedding; không gửi reference answer, quote hoặc nhãn đến API.

Phép đo chính lọc theo tài liệu đang đọc. Hit@5 đạt khi một chunk độc lập trong top 5 chứa một phần hoặc toàn bộ quote chuẩn đúng document/page. Đối chiếu bằng chuỗi word tokens liên tiếp sau chuẩn hóa NFKC/casefold; không chỉ kiểm tra trùng trang hoặc trùng ID cũ. Các span qua hai chunk được ghi thành nhóm nguồn.

“Đủ bằng chứng” là tiêu chí riêng: toàn bộ quote chuẩn phải hiện diện trong top 5 cộng ngữ cảnh phụ đi kèm. Một câu tìm được một phần bằng chứng vẫn có thể Hit@5 nhưng chưa đủ để trả lời. Không dùng chunk chỉ làm ngữ cảnh để nâng điểm Hit@5.

## Kết quả từng câu

| Câu | Môn | Hit@5 | Hạng nguồn liên quan đầu tiên | Đủ mọi quote |
| --- | --- | --- | --- | --- |
| DEV-01 | HCI | Đạt | 4 | Có |
| DEV-02 | HCI | Đạt | 1 | Có |
| DEV-03 | HCI | Đạt | 1 | Có |
| DEV-04 | HCI | Trượt | — | Không |
| DEV-05 | HCI | Trượt | — | Không |
| DEV-06 | HCI | Đạt | 1 | Không |
| DEV-07 | HCI | Trượt | — | Không |
| DEV-08 | HCI | Đạt | 1 | Có |
| DEV-09 | HCI | Đạt | 1 | Có |
| DEV-10 | HCI | Đạt | 1 | Có |
| DEV-11 | HCI | Đạt | 2 | Có |
| DEV-12 | HCI | Đạt | 1 | Có |
| DEV-13 | HCI | Đạt | 1 | Có |
| DEV-17 | DSA | Đạt | 1 | Có |
| DEV-18 | DSA | Đạt | 1 | Có |
| DEV-19 | DSA | Đạt | 1 | Có |

Đầy đủ text, source IDs, trang, điểm cosine, ngữ cảnh, đối chiếu quote và thứ hạng nguồn chuẩn nằm trong [retrieval-dev.json](reports/retrieval-dev.json). Không suy ra tỷ lệ chất lượng đáp án từ các điểm truy xuất này.

## Lỗi và giới hạn còn lại

- **DEV-04, HCI trang 10:** giải thích pitch/loudness/timbre bị T04 xếp `structured_layout`, không có ứng viên độc lập cùng trang. Bằng chứng tồn tại nhưng không vào được tập truy xuất.
- **DEV-05, HCI trang 13:** danh sách receptor bị loại theo cùng chính sách; không có anchor độc lập để gắn ngữ cảnh.
- **DEV-07, HCI trang 17:** giải thích sensory memory bị xếp `structured_layout`, cũng không có anchor độc lập.
- **DEV-06, HCI trang 16:** chunk chứa sensory/working memory đứng hạng 1, chunk có long-term memory đứng hạng 13. Mở rộng ngữ cảnh hiện chỉ lấy đoạn phụ, chưa lấy chunk độc lập liền kề; kết quả thiếu một loại trí nhớ.
- **DEV-01/DEV-11:** đủ bằng chứng ở hạng 4/hạng 2, nhưng top 1 chưa phải nguồn trả lời đầy đủ. T13 không nên chỉ dùng hit đầu tiên.

Ba ca trượt không thể được giải quyết bằng thay ngưỡng cosine vì bằng chứng bị loại trước bước xếp hạng. Hướng tiếp theo là rà văn bản dạng danh sách theo bố cục/nguồn T04 để xây chính sách đơn vị truy xuất phù hợp, đồng thời thử mở rộng ngữ cảnh liền kề có giới hạn. Đây là đề xuất, chưa áp dụng vào bản baseline. Tệp [failure-cases-t09b.json](reports/failure-cases-t09b.json) giữ nguyên lỗi, nguyên nhân và hướng xử lý.

Phép đo nhỏ, trên dev, không phải kiểm định tổng quát hoặc đánh giá holdout. Chưa kiểm thử tải/đồng thời, chưa sinh đáp án và chưa nối endpoint hỏi đáp của ứng dụng.

## Bàn giao và tiếp nhận

- Code lấy từ [nhánh T09.b trên GitHub](https://github.com/mkdayyyy/adaptive-reading-assistant/tree/feat/t09b-rag/retrieval); không đóng kèm code trong ZIP. `open_retriever(...)` hỗ trợ cả index đơn và collection.
- Cấu hình chạy thật nằm trong `index/hci-dsa-v1/` và hai index con; không đóng kèm bản cấu hình tham chiếu trùng lặp.
- Bằng chứng đo nằm trong `evaluation/t09b-dev-v1/`; báo cáo lỗi, xác minh và kết quả kiểm thử tóm tắt nằm trong `reports/`. Trên GitHub có bản kết quả để review trực tiếp.
- Runtime: ZIP **T09b-RAG-HCI-DSA.zip** có `data/`, `index/`, `evaluation/`, raw responses và `SHA256SUMS.json`; không có key/holdout.
- [Hướng dẫn GitHub](https://github.com/mkdayyyy/adaptive-reading-assistant/tree/feat/t09b-rag/retrieval) có lệnh chạy và hướng dẫn T13/T16; `HUONG-DAN.md` trong ZIP mô tả cách nạp dữ liệu. Backend cần phục vụ PDF/nạp source metadata đúng snapshot; code này chưa tự tạo route hoặc sửa luồng mock.

T09.a và ZIP cũ giữ nguyên. Hạn đợt b được đáp ứng bằng index/callable, đủ 16 kết quả dev và lỗi còn lại; việc chưa đạt 14/16 được ghi rõ để phía tích hợp cân nhắc giới hạn. Thời điểm chạy kỹ thuật trong JSON được giữ nguyên để đối chiếu.
