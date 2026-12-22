from http.server import BaseHTTPRequestHandler
from urllib.parse import urlparse, parse_qs
import hashlib
import hmac
import json
import os
import secrets
import urllib.request

MATA_KULIAH = ("Algoritma Pemrograman", "Pengenalan Pemrograman", "Statistika",
                "Kalkulus", "Agama", "Pancasila", "Studi Kebantenan",
                "Teknologi dan Transformasi Digital")
BOBOT = {"A": 4, "B": 3, "C": 2, "D": 1, "E": 0}

# Penyimpanan: Upstash Redis di Vercel, atau file data.json saat dijalankan lokal
KUNCI = "data_mahasiswa"
REDIS_URL = os.environ.get("KV_REST_API_URL") or os.environ.get("UPSTASH_REDIS_REST_URL")
REDIS_TOKEN = os.environ.get("KV_REST_API_TOKEN") or os.environ.get("UPSTASH_REDIS_REST_TOKEN")
KATA_SANDI = os.environ.get("KATA_SANDI", "")
FOLDER_PROYEK = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FILE_LOKAL = os.path.join(FOLDER_PROYEK, "data.json")


# ---------- Penyimpanan ----------
def redis(*perintah):
    req = urllib.request.Request(
        REDIS_URL,
        data=json.dumps(list(perintah)).encode("utf-8"),
        headers={"Authorization": f"Bearer {REDIS_TOKEN}",
                 "Content-Type": "application/json"},
        method="POST")
    with urllib.request.urlopen(req, timeout=10) as r:
        return json.loads(r.read())["result"]


def muat_data():
    if REDIS_URL and REDIS_TOKEN:
        teks = redis("GET", KUNCI)
        return json.loads(teks) if teks else []
    if os.path.exists(FILE_LOKAL):
        with open(FILE_LOKAL, encoding="utf-8") as f:
            return json.load(f)
    return []


def simpan_data(data):
    if REDIS_URL and REDIS_TOKEN:
        redis("SET", KUNCI, json.dumps(data))
    else:
        with open(FILE_LOKAL, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)


# ---------- Logika ----------
def hitung_grade(rata):
    if rata >= 85:
        return "A"
    elif rata >= 75:
        return "B"
    elif rata >= 65:
        return "C"
    elif rata >= 50:
        return "D"
    return "E"


def hitung_ipk(nilai):
    total = 0
    for n in nilai.values():
        total += BOBOT[hitung_grade(n)]
    return total / len(nilai)


def buat_hash(sandi, garam=None):
    garam = garam or secrets.token_hex(16)
    h = hashlib.pbkdf2_hmac("sha256", sandi.encode("utf-8"),
                            bytes.fromhex(garam), 100000).hex()
    return garam, h


def boleh_ubah(mhs, sandi):
    """Benar jika sandi milik mahasiswa itu, atau sandi admin (KATA_SANDI)."""
    if not isinstance(sandi, str) or sandi == "":
        return False
    if KATA_SANDI and hmac.compare_digest(sandi.encode("utf-8"), KATA_SANDI.encode("utf-8")):
        return True
    if "hash" not in mhs:
        return False
    _, h = buat_hash(sandi, mhs["garam"])
    return hmac.compare_digest(h, mhs["hash"])


def lengkap(m):
    rata = sum(m["nilai"].values()) / len(m["nilai"])
    return {"nim": m["nim"], "nama": m["nama"], "nilai": m["nilai"],
            "rata": rata, "grade": hitung_grade(rata),
            "ipk": hitung_ipk(m["nilai"])}


def cari_index(data, nim):
    for i, m in enumerate(data):
        if m["nim"] == nim:
            return i
    return -1


def validasi(data, body, baru):
    if not isinstance(body, dict):
        return "Data tidak valid!"
    nim = str(body.get("nim", "")).strip()
    nama = str(body.get("nama", "")).strip()
    nilai = body.get("nilai", {})
    if baru:
        if nim == "":
            return "NIM tidak boleh kosong!"
        if cari_index(data, nim) != -1:
            return "NIM sudah terdaftar!"
    if nama == "":
        return "Nama tidak boleh kosong!"
    if not isinstance(nilai, dict):
        return "Nilai tidak valid!"
    for mk in MATA_KULIAH:
        n = nilai.get(mk)
        if isinstance(n, bool) or not isinstance(n, (int, float)) or not 0 <= n <= 100:
            return f"Nilai {mk} harus angka 0-100."
    if baru:
        sandi = body.get("sandi", "")
        if not isinstance(sandi, str) or len(sandi) < 6:
            return "Kata sandi minimal 6 karakter."
    return None


def bersihkan_nilai(nilai):
    return {mk: float(nilai[mk]) for mk in MATA_KULIAH}


def daftar_mahasiswa(data, q, grade):
    semua = [lengkap(m) for m in data]
    hasil = []
    for m in semua:
        cocok = q in m["nim"].lower() or q in m["nama"].lower()
        if cocok and (grade == "" or m["grade"] == grade):
            hasil.append(m)
    ringkasan = {"total": len(semua), "rata_kelas": 0, "tertinggi": None}
    if semua:
        ringkasan["rata_kelas"] = sum(m["rata"] for m in semua) / len(semua)
        terbaik = max(semua, key=lambda m: m["rata"])
        ringkasan["tertinggi"] = {"nama": terbaik["nama"], "rata": terbaik["rata"]}
    return {"daftar": hasil, "ringkasan": ringkasan}


def ranking_ipk(data):
    semua = [lengkap(m) for m in data]
    return sorted(semua, key=lambda m: (m["ipk"], m["rata"]), reverse=True)


def statistik(data):
    hasil = []
    if len(data) == 0:
        return hasil
    for mk in MATA_KULIAH:
        daftar = [m["nilai"][mk] for m in data if mk in m["nilai"]]
        if not daftar:
            continue
        hasil.append({"mk": mk, "rata": sum(daftar) / len(daftar),
                      "max": max(daftar), "min": min(daftar)})
    return hasil


# ---------- Handler Vercel ----------
class handler(BaseHTTPRequestHandler):
    def kirim(self, kode, isi, tipe="application/json"):
        body = isi if isinstance(isi, bytes) else json.dumps(isi).encode("utf-8")
        self.send_response(kode)
        self.send_header("Content-Type", tipe)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def baca_body(self):
        panjang = int(self.headers.get("Content-Length", 0))
        try:
            return json.loads(self.rfile.read(panjang))
        except ValueError:
            return None

    def proses(self, fungsi):
        try:
            fungsi(parse_qs(urlparse(self.path).query))
        except Exception:
            self.kirim(500, {"pesan": "Gagal mengakses penyimpanan data."})

    def do_GET(self):
        if urlparse(self.path).path == "/":      # hanya dipakai saat lokal
            with open(os.path.join(FOLDER_PROYEK, "public", "index.html"), "rb") as f:
                self.kirim(200, f.read(), "text/html; charset=utf-8")
            return
        self.proses(self.ambil)

    def do_POST(self):
        aksi = parse_qs(urlparse(self.path).query).get("aksi", [""])[0]
        self.proses(self.cek if aksi == "cek" else self.tambah)

    def do_PUT(self):
        self.proses(self.ubah)

    def do_DELETE(self):
        self.proses(self.hapus)

    def ambil(self, p):
        data = muat_data()
        aksi = p.get("aksi", [""])[0]
        if aksi == "ranking":
            self.kirim(200, ranking_ipk(data))
        elif aksi == "statistik":
            self.kirim(200, statistik(data))
        else:
            q = p.get("q", [""])[0].strip().lower()
            grade = p.get("grade", [""])[0].strip().upper()
            self.kirim(200, daftar_mahasiswa(data, q, grade))

    def cek(self, p):
        data = muat_data()
        idx = cari_index(data, p.get("nim", [""])[0])
        if idx == -1:
            self.kirim(404, {"pesan": "Data tidak ditemukan."})
            return
        body = self.baca_body()
        if not boleh_ubah(data[idx], body.get("sandi") if isinstance(body, dict) else None):
            self.kirim(403, {"pesan": "Kata sandi salah."})
            return
        self.kirim(200, {"pesan": "ok"})

    def tambah(self, p):
        data = muat_data()
        body = self.baca_body()
        pesan = validasi(data, body, True)
        if pesan:
            self.kirim(400, {"pesan": pesan})
            return
        garam, h = buat_hash(body["sandi"])
        mhs = {"nim": str(body["nim"]).strip(), "nama": str(body["nama"]).strip(),
               "nilai": bersihkan_nilai(body["nilai"]), "garam": garam, "hash": h}
        data.append(mhs)
        simpan_data(data)
        self.kirim(201, lengkap(mhs))

    def ubah(self, p):
        data = muat_data()
        idx = cari_index(data, p.get("nim", [""])[0])
        if idx == -1:
            self.kirim(404, {"pesan": "Data tidak ditemukan."})
            return
        body = self.baca_body()
        if not boleh_ubah(data[idx], body.get("sandi") if isinstance(body, dict) else None):
            self.kirim(403, {"pesan": "Kata sandi salah."})
            return
        pesan = validasi(data, body, False)
        if pesan:
            self.kirim(400, {"pesan": pesan})
            return
        data[idx]["nama"] = str(body["nama"]).strip()
        data[idx]["nilai"] = bersihkan_nilai(body["nilai"])
        simpan_data(data)
        self.kirim(200, lengkap(data[idx]))

    def hapus(self, p):
        data = muat_data()
        idx = cari_index(data, p.get("nim", [""])[0])
        if idx == -1:
            self.kirim(404, {"pesan": "Data tidak ditemukan."})
            return
        body = self.baca_body()
        if not boleh_ubah(data[idx], body.get("sandi") if isinstance(body, dict) else None):
            self.kirim(403, {"pesan": "Kata sandi salah."})
            return
        data.pop(idx)
        simpan_data(data)
        self.kirim(200, {"pesan": "Data berhasil dihapus."})


# Menjalankan lokal: python api/mahasiswa.py  ->  http://localhost:8000
if __name__ == "__main__":
    from http.server import HTTPServer
    print("Buka http://localhost:8000  (Ctrl+C untuk berhenti)")
    HTTPServer(("localhost", 8000), handler).serve_forever()
