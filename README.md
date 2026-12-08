# LingoLift

LingoLift adalah chatbot pembelajaran bahasa Inggris berbasis Streamlit. Buka
aplikasi dan langsung masuk ke tampilan chat — seperti aplikasi chat biasa:
sidebar berisi tombol New chat, kotak Search chats, dan riwayat chat; area
utama menampilkan percakapan dengan AI tutor berbasis OpenAI-compatible API.
AI selalu membalas dalam bahasa Inggris, walau pengguna menulis dalam bahasa
Indonesia.

## Kebutuhan

- Python 3.10 atau lebih baru
- Internet untuk instalasi package dan provider AI
- API key OpenAI-compatible jika ingin memakai AI live. API key bersifat opsional karena aplikasi memiliki demo mode.

## Menjalankan di Windows

Buka PowerShell dari folder project, lalu jalankan:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Buat file `.env` di root project jika ingin mengaktifkan AI live:

```powershell
New-Item .env -ItemType File
```

Isi `.env` dengan konfigurasi provider yang digunakan. Contoh Agent Router:

```dotenv
OPENAI_API_KEY=isi_api_key_di_sini
OPENAI_BASE_URL=https://agentrouter.org/v1
OPENAI_MODEL=deepseek-v4-flash
```

Jalankan aplikasi:

```powershell
streamlit run app.py
```

Buka alamat yang ditampilkan Streamlit, biasanya `http://localhost:8501`.

## Akun (login multi-user)

Aplikasi dikunci di balik layar login: pilih tab **Masuk** atau **Daftar**.
Username 3-20 karakter (huruf, angka, underscore), password minimal 6
karakter. Setiap akun hanya melihat chat-nya sendiri. Password disimpan
sebagai hash PBKDF2-HMAC-SHA256 dengan salt acak, bukan plaintext.

## Demo mode

Jika `OPENAI_API_KEY` belum diisi, aplikasi tetap bisa dijalankan. Chatbot akan memakai respons demo.

## Provider lain

Provider lain yang kompatibel dengan OpenAI bisa digunakan dengan mengganti `OPENAI_BASE_URL` dan `OPENAI_MODEL` di `.env`.

## Troubleshooting

- Jika PowerShell menolak aktivasi virtual environment, gunakan `.venv\Scripts\python.exe -m pip install -r requirements.txt`.
- Jika package belum terbaca, pastikan virtual environment aktif dan jalankan ulang `pip install -r requirements.txt`.
- Jangan commit file `.env` karena berisi API key.

## Struktur fitur

- `app.py`: entry point, sidebar (New chat, Search chats, riwayat chat), dan tampilan thread.
- `services.py`: service chatbot dan konfigurasi provider AI.
- `storage.py`: penyimpanan akun, thread, dan pesan chat di SQLite (`data/lingolift.db`).
- `ui/chat.py`: tampilan thread percakapan dengan AI tutor.
- `ui/styles.py`: tampilan bersama.
