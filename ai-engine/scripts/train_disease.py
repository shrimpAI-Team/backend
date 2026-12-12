#!/usr/bin/env python3
"""
shrimpAI - Kịch bản huấn luyện mô hình AI phân loại bệnh lý tôm (YOLOv8 Classification)
Mô hình tự động:
1. Đọc dữ liệu từ datasets/shrimp_diseases (train/val)
2. Fine-tuning từ pre-trained YOLOv8n-cls
3. Xuất model tốt nhất vào models/shrimp_disease_best.pt
"""

import os
import sys
import io
import argparse
from pathlib import Path

# Thiết lập UTF-8 stdout trên Windows console
if sys.platform == "win32":
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
    sys.stderr = io.TextIOWrapper(sys.stderr.buffer, encoding="utf-8", errors="replace")

# Tự động chuyển tiếp thực thi sang Python venv của dự án nếu môi trường ngoài thiếu ultralytics
_current_py = Path(sys.executable).resolve()
_venv_py = Path(__file__).resolve().parent.parent / "venv" / "Scripts" / "python.exe"
if _venv_py.exists() and _current_py != _venv_py.resolve():
    try:
        import ultralytics
    except ImportError:
        import subprocess
        print(f"🔄 [shrimpAI] Môi trường Python hiện tại ({_current_py.name}) chưa cài 'ultralytics'.")
        print(f"🚀 Tự động chuyển tiếp sang Python Virtual Environment của dự án:\n   👉 {_venv_py}\n")
        cmd = [str(_venv_py), str(Path(__file__).resolve())] + sys.argv[1:]
        res = subprocess.run(cmd, check=False)
        sys.exit(res.returncode)


def train_disease_model(
    epochs: int = 30,
    batch_size: int = 16,
    img_size: int = 224,
    model_name: str = "yolov8n-cls.pt",
    device: str = ""
):
    root_dir = Path(__file__).resolve().parent.parent
    dataset_dir = root_dir / "datasets" / "shrimp_diseases"
    models_dir = root_dir / "models"
    models_dir.mkdir(parents=True, exist_ok=True)

    if not dataset_dir.exists():
        print(f"❌ Không tìm thấy thư mục dataset tại: {dataset_dir}")
        print("💡 Hãy chạy kịch bản cào dữ liệu trước:")
        print("   python crawl_diseases.py --limit 60")
        sys.exit(1)

    train_dir = dataset_dir / "train"
    val_dir = dataset_dir / "val"

    if not train_dir.exists() or not val_dir.exists():
        print("❌ Dataset chưa đầy đủ hai thư mục train/ và val/!")
        sys.exit(1)

    classes = [d.name for d in train_dir.iterdir() if d.is_dir()]
    print("\n" + "=" * 65)
    print("🦐 shrimpAI - HUẤN LUYỆN MÔ HÌNH NHẬN DIỆN BỆNH LÝ TÔM")
    print("=" * 65)
    print(f"📁 Dataset path:    {dataset_dir}")
    print(f"🏷️ Số lớp bệnh lý: {len(classes)} ({', '.join(classes)})")
    print(f"⚙️ Epochs:          {epochs}")
    print(f"📦 Batch size:      {batch_size}")
    print(f"🖼️ Image size:      {img_size}x{img_size}")
    print(f"🧠 Base model:      {model_name}")
    print("=" * 65 + "\n")

    try:
        from ultralytics import YOLO
    except ImportError:
        print("❌ Chưa cài đặt thư viện ultralytics. Hãy chạy: pip install ultralytics")
        sys.exit(1)

    # Khởi tạo mô hình
    model = YOLO(model_name)

    # Bắt đầu quá trình huấn luyện
    results = model.train(
        data=str(dataset_dir),
        epochs=epochs,
        imgsz=img_size,
        batch=batch_size,
        device=device if device else None,
        project=str(models_dir / "runs"),
        name="shrimp_disease_cls",
        exist_ok=True,
        verbose=True
    )

    # Sao chép model best.pt sang vị trí chuẩn models/shrimp_disease_best.pt
    best_weights = models_dir / "runs" / "shrimp_disease_cls" / "weights" / "best.pt"
    target_weights = models_dir / "shrimp_disease_best.pt"

    if best_weights.exists():
        import shutil
        shutil.copy2(best_weights, target_weights)
        print("\n" + "=" * 65)
        print("🎉 HUẤN LUYỆN HOÀN TẤT THÀNH CÔNG!")
        print(f"💾 Model trọng số tốt nhất đã được lưu tại:")
        print(f"   👉 {target_weights}")
        print("=" * 65 + "\n")
    else:
        print(f"⚠️ Quá trình huấn luyện xong nhưng không tìm thấy file {best_weights}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Huấn luyện mô hình phân loại bệnh lý tôm AI")
    parser.add_argument("--epochs", type=int, default=30, help="Số epoch huấn luyện (mặc định: 30)")
    parser.add_argument("--batch", type=int, default=16, help="Kích thước batch (mặc định: 16)")
    parser.add_argument("--imgsz", type=int, default=224, help="Kích thước ảnh đầu vào (mặc định: 224)")
    parser.add_argument("--model", type=str, default="yolov8n-cls.pt", help="Mô hình base (mặc định: yolov8n-cls.pt)")
    parser.add_argument("--device", type=str, default="", help="Thiết bị tính toán: 0, 1 hoặc cpu")

    args = parser.parse_args()
    train_disease_model(
        epochs=args.epochs,
        batch_size=args.batch,
        img_size=args.imgsz,
        model_name=args.model,
        device=args.device
    )
