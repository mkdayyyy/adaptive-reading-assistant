# T22 — Đề nghị đổi mức và baseline M1

T22 mở rộng dịch vụ phiên đọc T18 bằng Python/FastAPI và SQLite. Phiên bản module là `1.1.0`, envelope tiếp tục dùng `t18.v1` và quy tắc mẫu dùng `t22.rules.v1`.

## Chạy với dữ liệu mẫu

Từ thư mục gốc đã cài `requirements-dev.txt`, chạy các lệnh sau.

```powershell
.venv\Scripts\python -m reading_sessions --database data/t22.sqlite --port 3022
```

Mở Swagger tại `http://127.0.0.1:3022/docs`. Tất cả endpoint phiên đọc dùng header `X-User-ID`. Khi ghép cùng T18/T06/T16, dùng cùng đường dẫn SQLite chứa phiên và tài liệu.

```powershell
.venv\Scripts\python scripts/verify-t22.py
.venv\Scripts\python scripts/build-t18-contracts.py --check
```

Verifier tạo dữ liệu thử trong DB tạm, lưu kết quả kiểm thử, snapshot mở lại và CSV/JSONL tại `docs/t22/evidence/`. Ví dụ request/response đầy đủ nằm trong tệp mẫu. Khi chạy lại trên DB mới, lấy `revision` và `proposal_id` từ response thực tế của từng bước. [Luồng API mẫu](../../contracts/t22/examples/session-flow.json)

## Quy tắc mẫu đang dùng

Các ngưỡng và tên chế độ dưới đây là lựa chọn triển khai trong lúc chờ nhóm xác nhận. Cấu hình được đọc từ `config/adaptation.json` khi khởi tạo ứng dụng. Khi đổi quy tắc, cập nhật `version` và khởi động lại dịch vụ. [Cấu hình](../../config/adaptation.json)

| Tín hiệu | Kết quả |
| --- | --- |
| Feedback chưa hiểu | Đề nghị tăng một mức |
| Feedback đã hiểu | Đề nghị giảm một mức |
| Quiz dưới 60% | Đề nghị tăng một mức |
| Quiz từ 60% đến dưới 80% | Tín hiệu trung tính |
| Quiz từ 80% | Đề nghị giảm một mức |
| Feedback và quiz trái chiều | Giữ mức, trả lý do xung đột |
| Tín hiệu trung tính cùng một tín hiệu có hướng | Dùng hướng của tín hiệu có hướng |
| Đã ở M1 và muốn giảm, hoặc M3 và muốn tăng | Giữ mức, trả lý do giới hạn |
| Đang bật `keep_level` | Trả trạng thái suppressed cùng lý do giữ mức |
| Chế độ `baseline_m1` | Mức hiện tại và `effective_level` là M1, đề nghị được suppressed |

T22 đọc feedback và kết quả quiz đã lưu trong đúng phiên. Kết quả quiz đi qua validation T18, gồm schema, tính nhất quán đáp án và điểm. Contract kết quả T11 và T19 đều được ghim trong `contracts/t18/upstream/`, bao gồm phần bằng chứng nguồn mở rộng của T19. Đầu ra T07 cần đi qua API chấm quiz rồi ghi sự kiện `quiz.completed` vào T18. [Manifest đầu vào](../../contracts/t18/upstream/manifest.json)

T22 dùng feedback mới nhất của câu trả lời thành công mới nhất, và lượt quiz mới nhất trong phiên. Bằng chứng phải cùng tài liệu/ngữ cảnh và cùng mức hiện tại. Khi mức, chế độ hoặc tài liệu đã đổi, dữ liệu trước thay đổi nhận `STALE_EVIDENCE` trong chế độ thích ứng. Khi đang giữ mức hoặc baseline, dữ liệu thuộc phiên được tiếp nhận để trả lý do suppression. Bỏ giữ mức cho phép đánh giá lại bằng chứng còn phù hợp nếu dữ liệu đó mới được suppressed.

## API để T25 tích hợp

| Phương thức | Đường dẫn | Kết quả |
| --- | --- | --- |
| GET | `/api/v1/sessions/{session_id}/adaptation` | Mức hiện tại, mức hiệu lực, giữ mức, đề nghị đang chờ và cấu hình quy tắc |
| POST | `/api/v1/sessions/{session_id}/adaptation` | Ghi một sự kiện thích ứng và trả `receipt` cùng trạng thái `adaptation` |

Ba loại sự kiện cũng được nhận qua endpoint `/events` của T18. Swagger/OpenAPI và JSON Schema được sinh từ Pydantic. [OpenAPI](../../contracts/t18/openapi.json) · [JSON Schema](../../contracts/t18/schemas.json)

### Đánh giá đề nghị

Sau khi đã lưu feedback hoặc quiz vào T18, gửi một hoặc cả hai ID bằng chứng. `expected_revision` lấy từ snapshot hoặc trạng thái thích ứng mới nhất.

```json
{
  "expected_revision": 3,
  "event": {
    "event_id": "evaluate-001",
    "occurred_at": "2026-11-17T12:00:00.000Z",
    "versions": {"contract": "t18.v1", "app": "T25-demo"},
    "event_type": "adaptation.evaluated",
    "payload": {"feedback_id": "feedback-001"}
  }
}
```

Response có `adaptation.evaluation` với `outcome`, `reason_code`, `reason`, `from_level`, `to_level`, `proposal_id`, bằng chứng và bản chụp cấu hình. `outcome` nhận `proposed`, `keep` hoặc `suppressed`. Mức chỉ đổi khi có sự kiện đồng ý hợp lệ.

### Đồng ý hoặc từ chối

```json
{
  "expected_revision": 4,
  "event": {
    "event_id": "decision-001",
    "occurred_at": "2026-11-17T12:01:00.000Z",
    "versions": {"contract": "t18.v1", "app": "T25-demo"},
    "event_type": "adaptation.decided",
    "payload": {"proposal_id": "ID_FROM_EVALUATION", "decision": "accept"}
  }
}
```

Dùng `decision: "reject"` khi từ chối. Phản hồi đọc từ response thực tế trong luồng mẫu. Sau khi accept, `adaptation.current_level` và `effective_level` đổi sang mức đề nghị. Sau khi reject, mức giữ nguyên và pending proposal được dọn. Câu trả lời đã lưu giữ mức sinh ban đầu.

### Giữ mức và baseline

Dùng cùng envelope với `event_type: "adaptation.settings_changed"`. Payload có thể gồm `keep_level: true/false`, `mode: "adaptive"/"baseline_m1"` hoặc cả hai. Chuyển sang baseline đặt mức M1 ngay. Rời baseline giữ mức M1 cho đến lựa chọn tiếp theo của người dùng. Trạng thái giữ mức được lưu xuyên lần mở lại phiên.

Trong baseline, sự kiện T18 `level.changed` sang M2/M3 bị từ chối. Lượt hỏi gắn chế độ `baseline_m1` phải có request và response ở M1. Lịch sử của một lượt adaptive đang xử lý trước lúc chuyển chế độ được lưu theo chế độ ban đầu.

T25 đọc `effective_level` và `experimental_mode` trước khi tạo request hỏi đáp. T16 hiện có API hỏi đáp độc lập với session ID, vì vậy điểm nối T25 cần truyền mức hiệu lực này vào trường `level` của request và chụp chế độ khi gửi. Phần UI T23 có thể dùng `pending_proposal.reason` để hiển thị, rồi gửi `proposal_id` khi Đồng ý/Từ chối.

## Gửi trùng và xác nhận cũ

Giữ nguyên envelope, `event_id` và payload khi gửi lại cùng thao tác. Receipt trả `replayed: true` và mỗi lần nhận có `attempt_id` riêng. Việc kiểm tra replay được thực hiện trước revision nên gửi lại một xác nhận đã thành công giữ đúng kết quả nghiệp vụ. Response chứa trạng thái thích ứng hiện tại cùng kết quả đánh giá gốc của event khi có. T25 dùng `adaptation.revision` cho thao tác mới.

Một proposal đang chờ được đánh dấu stale khi có bằng chứng mới, câu trả lời mới, đổi tài liệu, mức, chế độ hoặc giữ mức. Đổi trang trong cùng PDF giữ đề nghị còn hiệu lực. Thay phiên bản cấu hình cũng làm xác nhận cũ bị từ chối. Cùng bộ ID bằng chứng đã tạo proposal được nhận diện khi đánh giá lại, kể cả sau khi người dùng từ chối.

| HTTP | Mã lỗi | Cách xử lý ở T25 |
| --- | --- | --- |
| 409 | `STALE_PROPOSAL` | Đọc lại trạng thái, dọn đề nghị cũ |
| 409 | `STALE_EVIDENCE` | Dùng feedback/quiz của ngữ cảnh hiện tại |
| 409 | `REVISION_CONFLICT` | Đọc lại trạng thái trước khi quyết định thao tác tiếp |
| 409 | `EVENT_ID_CONFLICT` | Đối chiếu payload của event gốc |
| 409 | `BASELINE_LEVEL_LOCKED` | Hiển thị M1 theo chế độ baseline |
| 422 | `BASELINE_LEVEL_MISMATCH` | Kiểm tra mức và chế độ đã chụp khi gửi câu hỏi |
| 404 | `PROPOSAL_NOT_FOUND`, `FEEDBACK_NOT_FOUND`, `QUIZ_NOT_FOUND` | Kiểm tra đúng người dùng, phiên và ID |

Mức, quyết định, sự kiện và lần gửi được cập nhật trong cùng giao dịch SQLite. Kết quả đánh giá gồm lý do và phiên bản policy xuất ở cột `adaptation_result_json` trong log T18. Migration T22 bổ sung ba bảng, đồng thời đưa các phiên cũ mang nhãn `baseline_m1` về mức M1 và tăng revision nếu cần.

## Các điểm cần nhóm xác nhận

- Ngưỡng quiz 60%/80%, hướng xử lý feedback và quy tắc khi tín hiệu trái chiều.
- Tên `baseline_m1` trong T25 và mẫu sự kiện đã thống nhất của nhóm.
- Hiếu/T25 dùng proposal ID và xử lý xác nhận cũ trong khung đề nghị của T23.
- Luồng chấm quiz T07 của nhóm sẽ bàn giao kết quả theo contract T11 hay T19 đã có trên GitHub.
