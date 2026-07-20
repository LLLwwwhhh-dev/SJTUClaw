"""read_attachment: 读取用户上传的附件内容（在 session 中）。支持 txt/docx/pdf。"""
import os
import sys

# Allow import from src/
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from src.file_reader import read_text, is_binary

def handler(args: dict) -> str:
    filename = args.get("filename", "")
    if not filename:
        return "[错误] 请提供附件文件名"

    data_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "data", "sessions")

    if not os.path.exists(data_dir):
        return "[错误] 无会话数据"

    for session_id in sorted(os.listdir(data_dir)):
        if not os.path.isdir(os.path.join(data_dir, session_id)):
            continue
        att_dir = os.path.join(data_dir, session_id, "attachments")
        if not os.path.exists(att_dir):
            continue
        meta_file = os.path.join(att_dir, "meta.json")
        if not os.path.exists(meta_file):
            continue
        try:
            import json
            with open(meta_file, "r", encoding="utf-8") as f:
                meta = json.load(f)
            for entry in meta:
                if entry.get("filename") == filename:
                    att_path = os.path.join(att_dir, f"{entry['id']}-{filename}")
                    if not os.path.exists(att_path):
                        continue
                    try:
                        if is_binary(att_path):
                            return f"[错误] 二进制文件无法读取: {filename}"
                        content = read_text(att_path)
                        return f"附件: {filename} ({len(content)} 字符)\n\n{content}"
                    except Exception as e:
                        return f"[错误] 读取附件失败: {e}"
        except:
            continue

    return f"[错误] 未找到附件: {filename}。当前会话中无此文件。"
