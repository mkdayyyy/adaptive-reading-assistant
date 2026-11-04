import { createApp } from './app.mjs';

const host = process.env.HOST ?? '127.0.0.1';
const port = Number(process.env.PORT ?? 3000);
if (!Number.isInteger(port) || port < 0 || port > 65535) throw new Error('PORT cần là số nguyên từ 0 đến 65535.');

const app = createApp();
app.server.on('error', async (error) => {
  console.error(`Không khởi động được máy chủ: ${error.code ?? 'UNKNOWN'}.`);
  await app.close();
  process.exitCode = 1;
});
app.server.listen(port, host, () => {
  console.log(`Ứng dụng đang chạy tại http://${host}:${app.server.address().port} (hỏi đáp mock, quiz FastAPI, SQLite).`);
});

for (const signal of ['SIGINT', 'SIGTERM']) {
  process.once(signal, async () => {
    await app.close();
    process.exitCode = 0;
  });
}
