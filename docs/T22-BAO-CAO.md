# T22 — Quy tắc đề nghị đổi mức và baseline M1

Triển khai ngày 17/11/2026 bằng FastAPI và SQLite trên module phiên đọc T18. Quy tắc mẫu nằm trong `config/adaptation.json`, phiên bản `t22.rules.v1`.

## Phạm vi đã thực hiện

| Yêu cầu | Thành phần bàn giao |
| --- | --- |
| Đề nghị từ quiz và feedback | Đọc ID bằng chứng đã lưu, tính hướng tăng/giảm một mức, trả lý do và policy |
| Người dùng xác nhận | Proposal có ID và trạng thái pending, accept/reject qua sự kiện T18 |
| Từ chối và giữ mức | Reject giữ mức hiện tại, keep_level được lưu trong SQLite |
| Baseline luôn M1 | Mức hiệu lực M1, chặn ghi mức cao hơn qua T18 và kiểm tra lượt hỏi gắn baseline |
| M1/M3, gửi trùng, xác nhận cũ | Kiểm thử qua API, gồm gửi xác nhận đồng thời, revision và rollback |
| Mở lại phiên | Phục hồi giữ mức và pending proposal từ DB |
| Đầu ra T25 | OpenAPI/JSON Schema cập nhật, ví dụ request/response và hướng dẫn điểm nối |

Các ngưỡng quiz 60%/80%, nhãn `baseline_m1` và cách xử lý tín hiệu trái chiều là cấu hình mẫu đang chờ nhóm xác nhận. Đã đối chiếu T23 và schema quiz T19 trên GitHub để chuẩn bị giao diện tích hợp.

## Chạy lại

Kiểm chứng ngày 17/11/2026 đạt **61/61 test**, gồm 20 ca T22, 22 ca T18 và 19 ca backend/upload. Luồng dữ liệu mẫu có **23 lượt API** đạt các điều kiện kiểm tra, snapshot trạng thái thích ứng trước/sau mở lại giống nhau hoàn toàn.

Kiểm tra hồi quy tích hợp T18 với T16/T11 đạt **11/11 ca**, sử dụng API/pipeline thật và test double cho embedding/HTTP mô hình. [Kết quả tích hợp](t22/evidence/t18-integration.json)

```powershell
.venv\Scripts\python scripts/verify-t22.py
.venv\Scripts\python scripts/build-t18-contracts.py --check
.venv\Scripts\python -m reading_sessions --database data/t22.sqlite --port 3022
```

Kết quả máy đọc nằm trong `docs/t22/evidence/verification.json`, chi tiết từng test trong `unittest.txt`. Luồng mẫu ghi request và response từ API TestClient, dùng dữ liệu mẫu cho câu trả lời và quiz. Các bước kiểm chứng gồm đề nghị, đồng ý, từ chối, giữ mức, baseline, quiz, replay, xác nhận cũ và khởi động lại. [Bằng chứng kiểm chứng](t22/evidence/verification.json) · [Luồng API mẫu](../contracts/t22/examples/session-flow.json)

Hai snapshot trước/sau mở lại được lưu để đối chiếu. Log CSV/JSONL giữ sự kiện, lần gửi và kết quả quy tắc. [Trước khi đóng](t22/evidence/before-restart.json) · [Sau khi mở lại](t22/evidence/after-restart.json) · [Contract cho T25](t22/CONTRACT.md)

T22 dùng kết quả chấm quiz được T18 kiểm tra theo contract T11 hoặc T19, bao gồm đáp án, điểm và nguồn. T25 đọc mức hiệu lực từ T22 trước khi gọi API hỏi đáp. Luồng generation tiếp tục do T16/T17 cung cấp.
