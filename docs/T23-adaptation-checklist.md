# T23 · Giao diện thích ứng mức giải thích

Ghi chú khi đọc trên nhánh T25: đây là thiết kế riêng của T23. Bản tích hợp dùng trạng thái T18/T22 ở server và cơ chế operation replay; xem [T25](T25.md) cùng [checklist hiện tại](t25/CHECKLIST.md). Ca T23-5b được thay bằng kiểm thử mất phản hồi và khôi phục thao tác T25. Ca quiz nêu ở cuối tài liệu đã qua trên bản tích hợp.

Chạy với API mẫu (mock mode), không đổi contract API.

## Thiết kế

- Chọn mức M1/M2/M3 bằng ô chọn sẵn có. Nút **Giữ mức này** bật/tắt khóa mức; lựa chọn lưu trong `localStorage` (`reading-assistant.level-prefs.v1`).
- Sau khi bấm **Đã hiểu / Chưa hiểu**, API trả `suggested_level`. Giao diện hiện khung **Đề nghị đổi mức** gồm lý do (dựa trên phản hồi, có ghi chú nếu tài liệu chưa có quiz) và hai nút **Đồng ý** / **Từ chối**.
- Mức đang chọn chỉ đổi khi bấm **Đồng ý** (hoặc người dùng tự chọn trong ô chọn). Khi đang giữ mức, đề nghị không hiện khung mà chỉ ghi chú.
- Nhãn mức của câu trả lời lấy từ `answer.level` do server trả về, không lấy từ ô chọn. Nếu khác mức đang chọn, hiện ghi chú giải thích.
- Phản hồi về muộn của câu cũ bị bỏ qua nếu câu khác đã hiển thị.
- Logic thuần nằm ở `frontend/adaptation-model.mjs`; giao diện ở `frontend/app.mjs`, `index.html`, `adaptation.css`.

## Checklist kịch bản

| # | Kịch bản | Kiểm chứng |
|---|----------|-----------|
| 1 | Chọn M1 / M2 / M3, mô tả và nhãn câu trả lời khớp | `T23-1` |
| 2 | Giữ mức: không hiện đề nghị, mức không đổi; bỏ giữ: đề nghị hiện lại; lưu tùy chọn | `T23-2`, unit `parsePrefs` |
| 3a | Đề nghị có lý do, mức chưa đổi trước khi đồng ý; đồng ý thì ô chọn đổi, câu trả lời cũ giữ nhãn cũ | `T23-3a` |
| 3b | Từ chối: mức giữ nguyên, khung đề nghị biến mất | `T23-3b` |
| 3c | Hiểu ở M3 → đề nghị M2; hiểu ở M1 → không đề nghị | `T23-3c`, unit `buildRecommendation` |
| 4 | Tài liệu không có quiz vẫn thích ứng, lý do nêu rõ chưa có quiz; tài liệu có quiz không nêu | `T23-4`, `T23-4b` |
| 5a | Câu trả lời về muộn giữ nhãn M1 dù người dùng đã chọn M3 trong lúc chờ | `T23-5a`, unit `levelMismatchNote` |
| 5b | Phản hồi về muộn của câu cũ không ảnh hưởng câu mới | `T23-5b` |

## Cách chạy

```
npm.cmd test                                   # unit: tests/adaptation-model.test.mjs
npx.cmd playwright test tests/e2e/adaptation.spec.mjs
node scripts/generate-openapi.mjs --check
```

## Lưu ý

`tests/e2e/quiz.spec.mjs` ca "submit grades, explains with a source link..." thất bại cả trên nhánh `feat/t19-unified-app` trước khi sửa đổi (kiểm tra bằng git stash), không do T23.
