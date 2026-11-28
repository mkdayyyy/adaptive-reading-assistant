# Trạm đọc và bản ứng viên T30

Bản hiện tại tích hợp T25 và bộ hồi quy T26, sửa lỗi mất trang khi reload nhanh và hai lỗi API biên. Code, model, prompt, policy, PDF và index được khóa bằng manifest. Đây là bản ứng viên: còn thiếu tệp T24/T28 và xác nhận phiên đối chiếu cùng nhóm để mở T32/T35.

Xem [hướng dẫn T30](docs/T30.md), [checklist](docs/t30/CHECKLIST.md) và [nền T25](docs/T25.md).

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements-dev.txt
npm ci
Copy-Item .env.example .env
# Đặt GEMINI_API_KEY trong .env, không ghi key vào file mẫu.
.venv\Scripts\python scripts/install-research-runtime.py
.venv\Scripts\python scripts/research-release.py check
.venv\Scripts\python scripts/research-release.py launch --dataset rehearsal --run-id rehearsal-01 --port 3030
```

Mở http://127.0.0.1:3030. Gói runtime dùng index đã khóa; không cần gọi embeddings lại. Kiểm tra Python/Node/dependency theo manifest nếu lệnh check báo khác phiên bản.

`npm run check` kiểm tra contract, PDF, cú pháp, backend và frontend unit. `npx playwright test` chạy hồi quy với mock có ghi nhãn; `npx playwright test -c playwright.live.config.mjs` chạy Gemini thật và dùng quota API.

Dữ liệu chạy thử nằm ở `data/rehearsal/{run_id}/`, tách khỏi `data/research/{run_id}/`. Mỗi log phiên có dataset, run ID và release ID. Lệnh `research-release.py check --ready` kiểm tra thêm bàn giao T24/T28, lỗi pilot và phiên chạy cùng Quân/nhóm; launcher nghiên cứu chỉ mở khi các điều kiện này đạt.
