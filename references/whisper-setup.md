# Whisper Setup for GPU (Windows)

## Install
```bash
pip install openai-whisper
```

## Verify CUDA
```bash
python -c "import torch; print(f'CUDA: {torch.cuda.is_available()}', torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"
```

Expected output:
```
CUDA: True NVIDIA GeForce RTX 4060 ...
```

If CUDA is False, reinstall PyTorch with CUDA:
```bash
pip install --force-reinstall torch torchvision torchaudio --index-url https://download.pytorch.org/whl/cu126
```

## Model
```bash
# Download small model (466MB) on first use
whisper --model small --model_dir ~/.hermes/whisper/models
```

## Troubleshooting

- **"FP16 is not supported on CPU"**: CUDA not detected. Reinstall PyTorch with CUDA.
- **"Numba needs NumPy 1.26 or less"**: Run `pip install "numpy<1.27" numba`.
- **Checksum mismatch**: Delete `.pt` file and re-download.
