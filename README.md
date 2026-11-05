# T13 — Generation M1 có dẫn nguồn

Nhánh này bổ sung module `generation/` trên nền T09.b. Backend/API và UI của T16 được bàn giao ở nhánh riêng.

Cài module từ gốc repo: `python -m pip install -e ./generation -e ./retrieval`.

- Hướng dẫn và callable: [generation/README.md](generation/README.md).
- Kết quả T13: [báo cáo](generation/reports/BAO-CAO-T13.md).
- Schema input/output: `generation/schemas/`.
- Wheel là dependency để T16 cài; cấu hình API và adapter do T16 quản lý.

Runtime truy xuất dùng gói T09.b đã bàn giao. Không cần dựng lại index để gọi generation.
