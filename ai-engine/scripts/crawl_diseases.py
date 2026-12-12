#!/usr/bin/env python3
"""
shrimpAI - Kịch bản tự động cào và thu thập dữ liệu bệnh lý trên tôm (Shrimp Diseases Dataset Crawler)
Thu thập hình ảnh từ các kho dữ liệu nghiên cứu thủy sản và công cụ tìm kiếm:
1. Bệnh đốm trắng (WSSV - White Spot Syndrome Virus)
2. Bệnh sữa tôm hùm (Milky Hemolymph Disease - Panulirus)
3. Bệnh đen mang / vàng mang (Black Gill Disease)
4. Bệnh đục cơ / hoại tử cơ (Infectious Myonecrosis / EHP / IMNV)
5. Bệnh phân trắng (White Feces Syndrome - WFS)
6. Tôm khỏe mạnh đối chứng (Healthy Controls)

Quy trình tự động:
- Tải ảnh độ phân giải cao
- Lọc bỏ ảnh hỏng, ảnh icon quá nhỏ (< 150x150 px)
- Khử trùng lặp ảnh bằng mã băm Perceptual Hash (dHash) & MD5
- Tự động phân chia 80% Train, 20% Val chuẩn cấu trúc YOLO Classification
"""

import os
import sys
import io
import shutil
import hashlib
import logging
import argparse
from pathlib import Path
from PIL import Image

# Thiết lập UTF-8 stdout trên Windows console
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# Tự động chuyển tiếp thực thi sang Python venv của dự án nếu môi trường ngoài thiếu thư viện
_current_py = Path(sys.executable).resolve()
_venv_py = Path(__file__).resolve().parent.parent / "venv" / "Scripts" / "python.exe"
if _venv_py.exists() and _current_py != _venv_py.resolve():
    try:
        import icrawler
    except ImportError:
        import subprocess
        print(f"🔄 [shrimpAI] Môi trường Python hiện tại ({_current_py.name}) chưa cài 'icrawler'.")
        print(f"🚀 Tự động chuyển tiếp sang Python Virtual Environment của dự án:\n   👉 {_venv_py}\n")
        cmd = [str(_venv_py), str(Path(__file__).resolve())] + sys.argv[1:]
        res = subprocess.run(cmd, check=False)
        sys.exit(res.returncode)

# Cấu hình logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S"
)
logger = logging.getLogger("shrimp_disease_crawler")

# Danh mục các bệnh lý thủy sản quan trọng trên tôm
# Sử dụng từ khóa chuyên ngành thủy sản + Bộ lọc loại trừ ẩm thực (-món, -nấu, -chiên, -hấp...)
SHRIMP_DISEASES = {
    "benh_dom_trang": {
        "name_vi": "Bệnh đốm trắng (WSSV)",
        "scientific_terms": ["White spot syndrome virus", "WSSV shrimp", "White spot disease Penaeus"],
        "search_keywords": [
            "\"bệnh đốm trắng\" WSSV giáp đầu ngực tôm -món -nấu -hấp -chiên -sốt -ăn",
            "\"white spot syndrome virus\" shrimp symptoms carapace -recipe -food -dish",
            "\"WSSV infected shrimp\" aquaculture pathology -cook -restaurant",
            "\"bệnh đốm trắng trên tôm thẻ\" ao nuôi thủy sản -chế_biến",
            "\"dấu hiệu đốm trắng\" tôm sú vỏ đầu ngực thủy sản",
            "shrimp WSSV white spot disease signs"
        ]
    },
    "benh_sua_tom_hum": {
        "name_vi": "Bệnh sữa tôm hùm (Milky Disease)",
        "scientific_terms": ["Milky hemolymph disease", "Panulirus milky disease"],
        "search_keywords": [
            "\"bệnh sữa tôm hùm\" Rickettsia thủy sản -món -nấu -nướng -hấp -sốt -ăn",
            "\"bệnh sữa\" \"tôm hùm\" dịch cơ đục trắng -chiên -nướng -ẩm_thực",
            "\"milky hemolymph disease\" Panulirus lobster -food -recipe -dish",
            "\"milky disease\" spiny lobster abdomen tissue -cook",
            "\"tôm hùm bị bệnh sữa\" viện nghiên cứu nuôi trồng thủy sản -món",
            "spiny lobster Panulirus milky hemolymph"
        ]
    },
    "benh_den_mang": {
        "name_vi": "Bệnh đen mang (Black Gill Disease)",
        "scientific_terms": ["Black gill disease", "Gill melanization shrimp"],
        "search_keywords": [
            "\"bệnh đen mang\" tôm mang melanin hoại tử thủy sản -món -nấu -hấp",
            "\"black gill disease\" Penaeus shrimp aquaculture -recipe -dish -food",
            "\"tôm bị đen mang\" mang vàng ao nuôi tôm thẻ -ẩm_thực -ăn",
            "\"shrimp gill melanization\" necrosis pathology -cook",
            "black gill disease shrimp penaeus monodon"
        ]
    },
    "benh_duc_co": {
        "name_vi": "Bệnh đục cơ / hoại tử cơ (EHP / IMNV)",
        "scientific_terms": ["Infectious myonecrosis virus", "IMNV", "EHP shrimp", "Muscle opacity"],
        "search_keywords": [
            "\"bệnh đục cơ\" tôm thẻ EHP IMNV hoại tử cơ -món -ăn -nấu -sốt",
            "\"Infectious myonecrosis\" shrimp white muscle opacity -recipe -dish",
            "\"tôm thẻ chân trắng bị đục thân đục cơ\" thủy sản -chế_biến",
            "\"EHP infected shrimp\" microsporidian aquaculture -cook",
            "shrimp muscle opacity IMNV pathology"
        ]
    },
    "benh_phan_trang": {
        "name_vi": "Bệnh phân trắng (White Feces Syndrome - WFS)",
        "scientific_terms": ["White feces syndrome shrimp", "WFS"],
        "search_keywords": [
            "\"bệnh phân trắng\" tôm thẻ WFS đường ruột thủy sản -món -nấu -ăn",
            "\"white feces syndrome\" shrimp Litopenaeus vannamei -recipe -dish",
            "\"hội chứng phân trắng trên tôm\" ao nuôi thủy sản -ẩm_thực",
            "shrimp white feces disease pathology"
        ]
    },
    "khoe_manh": {
        "name_vi": "Tôm khỏe mạnh đối chứng (Healthy Control)",
        "scientific_terms": ["Healthy shrimp", "Normal shrimp aquaculture"],
        "search_keywords": [
            "\"tôm thẻ chân trắng tươi sống\" bơi lội ao nuôi -món -chế_biến -nấu",
            "\"healthy live shrimp\" Litopenaeus vannamei aquaculture tank -food -recipe",
            "\"healthy tiger shrimp\" Penaeus monodon live -cook -dish",
            "\"tôm hùm bông sống khỏe mạnh\" trong bể nuôi thủy sản"
        ]
    }
}


def is_cooked_food_dish(image: Image.Image) -> bool:
    """
    Bộ lọc Thị giác Máy tính (AI Vision Filter):
    Tự động phát hiện và loại bỏ triệt để ảnh món ăn / đĩa tôm đã nấu chín!
    Nguyên lý sinh học: Khi tôm bị nấu chín ở nhiệt độ cao, sắc tố Astaxanthin bị giải phóng,
    khiến vỏ và thịt tôm chuyển màu ĐỎ CAM rực rỡ (khác biệt hoàn toàn so với tôm sống
    hoặc tôm bệnh có màu xám trong, xanh lục nhạt hoặc trắng đục dạng sữa).
    """
    try:
        import numpy as np
        # Convert sang RGB array
        arr = np.array(image.convert("RGB"), dtype=float)
        r = arr[:, :, 0]
        g = arr[:, :, 1]
        b = arr[:, :, 2]
        total_px = r.shape[0] * r.shape[1]

        # Vùng điểm ảnh đỏ cam đặc trưng của món tôm chiên, nướng, sốt bơ tỏi, hấp bia
        cooked_pixels = (r > 150) & (r > 1.30 * b) & (r > 1.12 * g) & (g > b)
        cooked_ratio = float(np.count_nonzero(cooked_pixels) / total_px)

        # Nếu mảng màu đỏ cam của tôm chín chiếm > 7% diện tích ảnh -> chắc chắn là đĩa thức ăn
        if cooked_ratio > 0.07:
            return True

        # Kiểm tra độ ấm trung bình (Warmth Index cao ở ảnh món ăn trên đĩa/bàn)
        mean_r = float(np.mean(r))
        mean_b = float(np.mean(b))
        if mean_r > 165 and (mean_r - mean_b) > 40:
            return True

        return False
    except Exception:
        return False


def calculate_dhash(image: Image.Image, hash_size: int = 8) -> int:
    """Tính toán khác biệt băm (Difference Hash - dHash) để phát hiện ảnh trùng lặp gần tuyệt đối"""
    # Resize về (hash_size + 1, hash_size) và chuyển xám
    resized = image.convert("L").resize((hash_size + 1, hash_size), Image.Resampling.LANCZOS)
    if hasattr(resized, "get_flattened_data"):
        pixels = list(resized.get_flattened_data())
    else:
        pixels = list(resized.getdata())

    # So sánh các pixel liền kề theo hàng ngang
    diff = []
    for row in range(hash_size):
        for col in range(hash_size):
            pixel_left = pixels[row * (hash_size + 1) + col]
            pixel_right = pixels[row * (hash_size + 1) + col + 1]
            diff.append(pixel_left > pixel_right)

    # Chuyển boolean list sang int bitmask
    decimal_value = 0
    for index, value in enumerate(diff):
        if value:
            decimal_value += 1 << index
    return decimal_value


def hamming_distance(hash1: int, hash2: int) -> int:
    """Tính khoảng cách Hamming giữa hai mã băm"""
    x = hash1 ^ hash2
    return bin(x).count("1")


def crawl_disease_images(
    disease_key: str,
    target_count: int,
    output_dir: Path,
    val_split: float = 0.2,
    min_size: int = 150
) -> dict:
    """Cào và xử lý ảnh cho 1 loại bệnh lý tôm cụ thể"""
    meta = SHRIMP_DISEASES.get(disease_key)
    if not meta:
        logger.warning(f"Không tìm thấy cấu hình cho bệnh: {disease_key}")
        return {"downloaded": 0, "valid": 0, "duplicates": 0}

    disease_name = meta["name_vi"]
    keywords = meta["search_keywords"]

    logger.info(f"\n{'='*70}")
    logger.info(f"🦐 Bắt đầu cào dữ liệu: [{meta['name_vi']}] (Key: {disease_key})")
    logger.info(f"🎯 Mục tiêu: {target_count} ảnh | Tỷ lệ Val: {int(val_split * 100)}%")
    logger.info(f"{'='*70}")

    train_dir = output_dir / "train" / disease_key
    val_dir = output_dir / "val" / disease_key
    temp_dir = output_dir / ".temp_crawl" / disease_key

    train_dir.mkdir(parents=True, exist_ok=True)
    val_dir.mkdir(parents=True, exist_ok=True)
    temp_dir.mkdir(parents=True, exist_ok=True)

    # Đọc hash các ảnh hiện có trong train & val để tránh cào lại
    known_md5 = set()
    known_dhash = []

    for existing_file in list(train_dir.glob("*.jpg")) + list(val_dir.glob("*.jpg")):
        try:
            with open(existing_file, "rb") as f:
                known_md5.add(hashlib.md5(f.read()).hexdigest())
            with Image.open(existing_file) as im:
                known_dhash.append(calculate_dhash(im))
        except Exception:
            continue

    logger.info(f"📂 Đã có sẵn {len(known_md5)} ảnh trong thư mục dataset.")

    try:
        from icrawler.builtin import BingImageCrawler
    except ImportError:
        logger.error("Chưa cài đặt icrawler! Chạy: pip install icrawler")
        return {"downloaded": 0, "valid": 0, "duplicates": 0}

    # Tính số ảnh cần cào thêm cho từng từ khóa
    images_per_kw = max(10, (target_count * 2) // len(keywords))

    downloaded_total = 0
    valid_added = 0
    duplicate_count = 0

    for kw_idx, kw in enumerate(keywords, start=1):
        if len(known_md5) >= target_count:
            logger.info(f"✓ Đã đạt đủ mục tiêu {target_count} ảnh cho bệnh [{disease_name}].")
            break

        logger.info(f"🔍 [{kw_idx}/{len(keywords)}] Tìm kiếm: '{kw}'...")
        kw_temp = temp_dir / f"kw_{kw_idx}"
        kw_temp.mkdir(parents=True, exist_ok=True)

        try:
            # Sử dụng BingImageCrawler độ tin cậy cao
            crawler = BingImageCrawler(
                storage={"root_dir": str(kw_temp)},
                downloader_threads=4,
                feeder_threads=1,
                parser_threads=2,
                log_level=logging.WARNING
            )
            crawler.crawl(
                keyword=kw,
                max_num=images_per_kw,
                min_size=(min_size, min_size),
                file_idx_offset=0
            )
        except Exception as e:
            logger.warning(f"⚠️ Lỗi khi cào từ khóa '{kw}': {e}")
            continue

        # Kiểm tra và lọc từng ảnh tải về
        for downloaded_img in list(kw_temp.glob("*.*")):
            downloaded_total += 1
            try:
                with open(download_file := downloaded_img, "rb") as f:
                    content = f.read()

                # 1. Kiểm tra MD5
                md5_val = hashlib.md5(content).hexdigest()
                if md5_val in known_md5:
                    duplicate_count += 1
                    downloaded_img.unlink(missing_ok=True)
                    continue

                # 2. Mở ảnh bằng PIL và kiểm tra tính hợp lệ
                with Image.open(download_file) as img:
                    img.verify()

                with Image.open(download_file) as img:
                    img = img.convert("RGB")
                    w, h = img.size

                    # Lọc kích thước tối thiểu
                    if w < min_size or h < min_size:
                        downloaded_img.unlink(missing_ok=True)
                        continue

                    # 3. Bộ lọc Thị giác AI: Loại bỏ triệt để ảnh món ăn / đĩa tôm nấu chín đỏ cam
                    if is_cooked_food_dish(img):
                        logger.info(f"   -> [Bỏ qua món ăn] Phát hiện ảnh đĩa tôm nấu chín/ẩm thực: {downloaded_img.name}")
                        downloaded_img.unlink(missing_ok=True)
                        continue

                    # 4. Kiểm tra dHash tương đồng (Perceptual Hash)
                    curr_dhash = calculate_dhash(img)
                    is_near_dup = False
                    for prev_h in known_dhash:
                        if hamming_distance(curr_dhash, prev_h) <= 4:  # Độ sai khác <= 4 bit coi là ảnh trùng
                            is_near_dup = True
                            break

                    if is_near_dup:
                        duplicate_count += 1
                        downloaded_img.unlink(missing_ok=True)
                        continue

                    # 4. Phân bổ vào train hoặc val
                    is_val = (len(known_md5) % int(1 / val_split) == 0) if val_split > 0 else False
                    dest_dir = val_dir if is_val else train_dir
                    file_idx = len(known_md5) + 1
                    final_filename = f"{disease_key}_{file_idx:04d}.jpg"
                    final_path = dest_dir / final_filename

                    img.save(final_path, "JPEG", quality=92)
                    known_md5.add(md5_val)
                    known_dhash.append(curr_dhash)
                    valid_added += 1

                downloaded_img.unlink(missing_ok=True)

            except Exception:
                downloaded_img.unlink(missing_ok=True)
                continue

        # Dọn thư mục tạm của từ khóa
        try:
            shutil.rmtree(kw_temp)
        except Exception:
            pass

    # Xóa toàn bộ temp folder của bệnh này
    try:
        shutil.rmtree(temp_dir)
    except Exception:
        pass

    final_train = len(list(train_dir.glob("*.jpg")))
    final_val = len(list(val_dir.glob("*.jpg")))
    logger.info(f"✅ Hoàn thành [{disease_name}]:")
    logger.info(f"   - Train: {final_train} ảnh")
    logger.info(f"   - Val:   {final_val} ảnh")
    logger.info(f"   - Loại bỏ trùng lặp: {duplicate_count} ảnh\n")

    return {
        "downloaded": downloaded_total,
        "valid_added": valid_added,
        "duplicates": duplicate_count,
        "total_train": final_train,
        "total_val": final_val
    }


def main():
    parser = argparse.ArgumentParser(
        description="shrimpAI - Thu thập dữ liệu hình ảnh các bệnh lý trên tôm để huấn luyện AI"
    )
    parser.add_argument(
        "--diseases",
        type=str,
        default="all",
        help="Danh sách mã bệnh (cách nhau dấu phẩy) hoặc 'all'. Các mã hợp lệ: benh_dom_trang, benh_sua_tom_hum, benh_den_mang, benh_duc_co, benh_phan_trang, khoe_manh"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=60,
        help="Số lượng ảnh mục tiêu cho mỗi loại bệnh lý (mặc định: 60 ảnh)"
    )
    parser.add_argument(
        "--val-split",
        type=float,
        default=0.2,
        help="Tỷ lệ phân chia tập validation (mặc định: 0.2 tức 20%%)"
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default=None,
        help="Thư mục lưu trữ dataset (mặc định: ai-engine/datasets/shrimp_diseases)"
    )
    parser.add_argument(
        "--min-size",
        type=int,
        default=160,
        help="Kích thước cạnh tối thiểu của ảnh (px, mặc định: 160)"
    )

    args = parser.parse_args()

    # Đường dẫn thư mục dataset
    root_dir = Path(__file__).resolve().parent.parent
    if args.output_dir:
        output_dir = Path(args.output_dir)
    else:
        output_dir = root_dir / "datasets" / "shrimp_diseases"

    output_dir.mkdir(parents=True, exist_ok=True)

    if args.diseases.strip().lower() == "all":
        selected_keys = list(SHRIMP_DISEASES.keys())
    else:
        selected_keys = [k.strip() for k in args.diseases.split(",") if k.strip() in SHRIMP_DISEASES]

    if not selected_keys:
        logger.error("❌ Không có mã bệnh hợp lệ nào được chọn!")
        print("\nDanh sách mã bệnh hợp lệ:")
        for k, v in SHRIMP_DISEASES.items():
            print(f"  - {k}: {v['name_vi']}")
        sys.exit(1)

    print("\n" + "=" * 70)
    print("🦐 shrimpAI - CÔNG CỤ CÀO DỮ LIỆU BỆNH LÝ TÔM TỰ ĐỘNG")
    print(f"📁 Thư mục lưu trữ: {output_dir}")
    print(f"🎯 Số lượng mục tiêu/loại: {args.limit} ảnh")
    print(f"📋 Danh mục bệnh thu thập ({len(selected_keys)} loại):")
    for k in selected_keys:
        print(f"   • {k}: {SHRIMP_DISEASES[k]['name_vi']}")
    print("=" * 70 + "\n")

    summary = {}
    for d_key in selected_keys:
        res = crawl_disease_images(
            disease_key=d_key,
            target_count=args.limit,
            output_dir=output_dir,
            val_split=args.val_split,
            min_size=args.min_size
        )
        summary[d_key] = res

    # Báo cáo tổng kết
    print("\n" + "=" * 70)
    print("📊 BÁO CÁO TỔNG KẾT THU THẬP DATASET BỆNH TÔM")
    print("=" * 70)
    print(f"{'Mã bệnh':<22} | {'Tên bệnh':<28} | {'Train':<7} | {'Val':<5} | {'Trùng lặp'}")
    print("-" * 75)
    total_train_all = 0
    total_val_all = 0
    for k, v in summary.items():
        name = SHRIMP_DISEASES[k]["name_vi"]
        train_p = output_dir / "train" / k
        val_p = output_dir / "val" / k
        tr = len(list(train_p.glob("*.jpg"))) if train_p.exists() else v.get("total_train", 0)
        va = len(list(val_p.glob("*.jpg"))) if val_p.exists() else v.get("total_val", 0)
        dp = v.get("duplicates", 0)
        total_train_all += tr
        total_val_all += va
        print(f"{k:<22} | {name:<28} | {tr:<7} | {va:<5} | {dp}")

    print("-" * 75)
    print(f"TỔNG CỘNG TOÀN BỘ: {total_train_all} Train + {total_val_all} Val = {total_train_all + total_val_all} ảnh")
    print("=" * 70)
    print(f"\n💡 Dataset đã sẵn sàng tại: {output_dir}")
    print("Để huấn luyện mô hình phân loại bệnh lý, chạy:")
    print("  python train_disease.py --epochs 30 --batch 16\n")


if __name__ == "__main__":
    main()
