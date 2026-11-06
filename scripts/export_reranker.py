"""把 bge-reranker-v2-m3 导出成 ONNX，供 GPU 推理使用。

CPU 上 ONNX int8 实测没有收益（ADR-018），这里导出的 fp32 模型只用于 CUDA。
导出的权重会写成外部数据文件（model.onnx.data），两个文件必须放在一起。
"""

import argparse
from pathlib import Path

import torch
from transformers import AutoModelForSequenceClassification, AutoTokenizer


class _Wrapper(torch.nn.Module):
    def __init__(self, model: torch.nn.Module):
        super().__init__()
        self.model = model

    def forward(self, input_ids, attention_mask):
        return self.model(input_ids=input_ids, attention_mask=attention_mask).logits


def main() -> None:
    parser = argparse.ArgumentParser(description="导出重排模型为 ONNX。")
    parser.add_argument("--model", default="BAAI/bge-reranker-v2-m3")
    parser.add_argument(
        "--output", type=Path, default=Path("data/reranker_onnx/model.onnx")
    )
    parser.add_argument("--opset", type=int, default=17)
    args = parser.parse_args()

    args.output.parent.mkdir(parents=True, exist_ok=True)
    tokenizer = AutoTokenizer.from_pretrained(args.model, local_files_only=True)
    model = AutoModelForSequenceClassification.from_pretrained(
        args.model, local_files_only=True
    ).eval()

    dummy = tokenizer(
        ["预热", "预热"],
        ["预热文本", "预热文本"],
        truncation="only_second",
        max_length=8,
        return_tensors="pt",
    )
    inputs = (dummy["input_ids"], dummy["attention_mask"])
    dynamic_axes = {
        "input_ids": {0: "batch", 1: "sequence"},
        "attention_mask": {0: "batch", 1: "sequence"},
        "logits": {0: "batch"},
    }
    torch.onnx.export(
        _Wrapper(model),
        inputs,
        str(args.output),
        input_names=["input_ids", "attention_mask"],
        output_names=["logits"],
        dynamic_axes=dynamic_axes,
        opset_version=args.opset,
        dynamo=False,
    )
    tokenizer.save_pretrained(args.output.parent)

    size = sum(p.stat().st_size for p in args.output.parent.iterdir()) / 1e6
    print(f"已导出：{args.output.parent}（{size:.0f} MB）")


if __name__ == "__main__":
    main()
