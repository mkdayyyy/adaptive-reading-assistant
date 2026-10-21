const concepts = [
  ['s1-visibility', /\b(visibility|visible|status|system state|trang thai|hien thi)\b/],
  ['s2-control', /\b(control|undo|redo|cancel|kiem soat|hoan tac|huy thao tac|quyen chu dong)\b/],
  ['s3-feedback', /\b(feedback|response|phan hoi)\b/],
  ['s4-adaptation', /\b(adaptation|adaptive|adaptivity|thich ung|m1|m2|m3)\b/],
];

function normalize(text) {
  return text.normalize('NFD').replace(/[\u0300-\u036f]/g, '').replace(/đ/g, 'd').replace(/Đ/g, 'D').toLowerCase();
}

export function findSource(question, sources) {
  const normalized = normalize(question);
  const match = concepts.find(([, pattern]) => pattern.test(normalized));
  return match ? sources.find((source) => source.id === match[0]) : undefined;
}

const explanations = {
  's1-visibility': {
    M1: 'Hệ thống cần cho người học biết điều gì đang diễn ra. Khi tải tài liệu, hãy hiển thị tiến độ; khi hoàn tất, hãy báo kết quả hoặc bước tiếp theo.',
    M2: 'Hiển thị trạng thái giúp người học biết hệ thống đang làm gì. Khi tải tài liệu, giao diện cần cho biết tiến độ và trạng thái hiện tại. Khi thao tác kết thúc, hệ thống cần xác nhận thành công hoặc nêu bước tiếp theo. Ví dụ: lúc mở PDF, người học thấy chỉ báo đang tải rồi nhận thông báo tài liệu đã sẵn sàng. Thông tin này giúp giảm sự không chắc chắn trong lúc chờ.',
    M3: '1. Khi người học mở tài liệu, cho biết thao tác tải đã bắt đầu.\n2. Trong lúc tải, hiển thị tiến độ và trạng thái hiện tại.\n3. Khi tải xong, xác nhận thành công hoặc giải thích bước người học cần thực hiện tiếp.\n4. Duy trì thông tin trạng thái rõ ràng để người học bớt không chắc chắn trong lúc chờ.',
  },
  's2-control': {
    M1: 'Người học cần có thể hoàn tác, hủy yêu cầu và quay lại nguồn. Hệ thống phải xin đồng ý trước khi đổi mức giải thích hoặc thay câu trả lời.',
    M2: 'Quyền kiểm soát cho phép người học rời khỏi trạng thái không mong muốn. Giao diện cần có cách hoàn tác, hủy yêu cầu, bỏ vùng chọn và quay lại nguồn. Ví dụ: chọn nhầm đoạn PDF thì người học có thể bỏ vùng chọn rồi trở lại đoạn cần đọc. Trước khi đổi mức giải thích hoặc thay câu trả lời, hệ thống cần hỏi ý kiến người học. Hãy giữ bản giải thích trước để họ có thể so sánh.',
    M3: '1. Cung cấp cách hoàn tác và thoát khỏi trạng thái người học không mong muốn.\n2. Cho phép hủy yêu cầu, bỏ vùng chọn và quay lại đoạn nguồn.\n3. Hỏi sự đồng ý trước khi đổi mức giải thích hoặc thay câu trả lời.\n4. Giữ bản giải thích trước để người học đối chiếu với bản mới.',
  },
  's3-feedback': {
    M1: 'Phản hồi cần gắn thao tác với một kết quả rõ ràng, hữu ích. Câu trả lời nên có số trang và đoạn nguồn được tô sáng. Khi nguồn chưa đủ, hệ thống cần nêu giới hạn và xin thêm ngữ cảnh.',
    M2: 'Phản hồi giúp người học thấy kết quả rõ ràng từ thao tác của mình. Sau một câu hỏi, hệ thống cần đưa câu trả lời kèm số trang. Đoạn hỗ trợ câu trả lời cần được tô sáng để người học kiểm tra bằng chứng. Ví dụ: người học bấm dẫn nguồn để xem đúng trang và đoạn PDF liên quan. Nếu nguồn không đủ, hệ thống cần nói rõ giới hạn và yêu cầu thêm ngữ cảnh.',
    M3: '1. Nhận câu hỏi của người học và cung cấp kết quả rõ ràng, hữu ích.\n2. Kèm số trang vào câu trả lời để xác định vị trí nguồn.\n3. Tô sáng đoạn hỗ trợ để người học kiểm tra bằng chứng trong PDF.\n4. Nếu nguồn không đủ để trả lời, nêu rõ giới hạn đó.\n5. Yêu cầu thêm ngữ cảnh khi cần bằng chứng bổ sung.',
  },
  's4-adaptation': {
    M1: 'Giải thích thích ứng cung cấp các mức chi tiết cho cùng một mục tiêu học. Hệ thống dựa vào phản hồi và kết quả quiz để đề xuất mức khác. Mức chỉ đổi khi người học đồng ý.',
    M2: 'Giải thích thích ứng giữ cùng mục tiêu học nhưng cung cấp các mức chi tiết khác nhau. Có thể bắt đầu bằng lời giải thích ngắn rồi bổ sung ví dụ hoặc hướng dẫn từng bước. Hệ thống dùng phản hồi của người học và kết quả quiz để đề xuất mức hỗ trợ khác. Ví dụ: khi người học chưa hiểu lời giải ngắn, hệ thống đề nghị thêm ví dụ hoặc các bước giải thích. Người học cần chấp nhận đề xuất trước khi mức hỗ trợ thay đổi.',
    M3: '1. Xác định cùng một mục tiêu học cho các mức giải thích.\n2. Bắt đầu bằng lời giải thích ngắn, đồng thời cho phép xem ví dụ hoặc hướng dẫn từng bước.\n3. Dùng phản hồi của người học và kết quả quiz để đề xuất mức hỗ trợ khác.\n4. Hiển thị đề xuất cho người học quyết định.\n5. Chỉ thay đổi mức sau khi người học chấp nhận đề xuất.',
  },
};

export function mockAnswer(source, level) {
  return explanations[source.id]?.[level] ?? 'Đoạn được chọn chưa có lời giải thích mẫu.';
}

export function suggestedLevel(currentLevel, understood) {
  const levels = ['M1', 'M2', 'M3'];
  const offset = understood ? -1 : 1;
  return levels[Math.max(0, Math.min(levels.length - 1, levels.indexOf(currentLevel) + offset))];
}
