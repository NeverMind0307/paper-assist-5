
import streamlit as st
import json, os, time, requests, zipfile, io, difflib
from datetime import datetime
from docx import Document

# ---------- Helpers ----------
def load_config(path="config.json"):
    if not os.path.exists(path):
        st.error("config.json not found. Please edit config.json to set your model endpoints and prompts.")
        st.stop()
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)

def call_openai_api(api_key, model, messages, api_base="https://api.openai.com/v1"):
    url = api_base.rstrip("/") + "/chat/completions"
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    payload = {"model": model, "messages": messages, "max_tokens": 2000, "temperature": 0}
    resp = requests.post(url, headers=headers, json=payload, timeout=60)
    resp.raise_for_status()
    return resp.json()

def call_custom_api(endpoint, api_key, payload):
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    resp = requests.post(endpoint, headers=headers, json=payload, timeout=60)
    resp.raise_for_status()
    return resp.json()

def safe_parse_json_from_text(text):
    # try to find a JSON substring
    text = text.strip()
    try:
        return json.loads(text)
    except Exception:
        # try to find first { ... } or [ ... ]
        start = text.find("{")
        if start != -1:
            try:
                return json.loads(text[start:])
            except Exception:
                pass
        start = text.find("[")
        if start != -1:
            try:
                return json.loads(text[start:])
            except Exception:
                pass
    return None

def docx_to_text(file_obj):
    doc = Document(file_obj)
    return "\n\n".join([p.text for p in doc.paragraphs])

def save_text_as_docx(text, path):
    doc = Document()
    for para in text.split("\n\n"):
        doc.add_paragraph(para)
    doc.save(path)

def word_level_edit_ops(original, edited):
    # return counts of deletions, insertions, replacements (approx) at word level
    o_words = original.split()
    e_words = edited.split()
    sm = difflib.SequenceMatcher(a=o_words, b=e_words)
    deletes = inserts = replaces = 0
    for tag, i1, i2, j1, j2 in sm.get_opcodes():
        if tag == "delete":
            deletes += (i2 - i1)
        elif tag == "insert":
            inserts += (j2 - j1)
        elif tag == "replace":
            replaces += max(i2-i1, j2-j1)
    return {"deleted_words": deletes, "inserted_words": inserts, "replaced_words": replaces}

# ---------- UI ----------

st.set_page_config(page_title="PaperAssist - Streamlit", layout="wide")
st.title("PaperAssist — AI-assisted paper revision (Streamlit)")

config = load_config("config.json")

with st.sidebar:
    st.header("Configuration")
    st.write("Edit `config.json` in the app folder to change model endpoints, prompts and error list.")
    api_key = st.text_input("API key (or leave blank to use API key from config)", type="password")
    if not api_key:
        api_key = config.get("api_key") or os.environ.get(config.get("api_key_env", ""), "")
    st.caption("Either paste an API key or set env var named in config.json -> api_key_env")

st.subheader("Student Info & Upload")
col1, col2 = st.columns([1,2])
with col1:
    student_name = st.text_input("姓名 (Name)")
    student_id = st.text_input("学号 (Student ID)")
with col2:
    uploaded_file = st.file_uploader("上传论文 (.docx 或 .txt)", type=["docx","txt"])

if not uploaded_file:
    st.info("请上传论文以继续 / Please upload a paper to continue.")
    st.stop()

# read text
file_ext = uploaded_file.name.split(".")[-1].lower()
if file_ext == "docx":
    student_text = docx_to_text(uploaded_file)
else:
    student_text = uploaded_file.read().decode("utf-8")

st.markdown("**论文预览 / Paper preview**")
st.text_area("Preview", student_text[:5000], height=200)

# Step 1: prepend prompt1 and call model1 (step-splitting)
prompt1 = config.get("prompt1", "")
input_for_model1 = prompt1 + "\n\n" + student_text
if st.button("提交给模型1：分步检测 (Submit to Model 1 - split into steps)"):
    with st.spinner("正在联系模型1..."):
        try:
            api_type = config.get("api_type", "openai")
            if api_type == "openai":
                messages = [{"role":"system","content":config.get("system_role", "You are an academic assistant.")},
                            {"role":"user","content": input_for_model1}]
                resp = call_openai_api(api_key, config["model1"]["name"], messages, api_base=config.get("openai_api_base","https://api.openai.com/v1"))
                text_out = resp["choices"][0]["message"]["content"]
            else:
                payload = {"input": input_for_model1, "model": config["model1"]["name"]}
                resp = call_custom_api(config["model1"]["endpoint"], api_key, payload)
                # expectancy: resp['output'] or resp['text']
                text_out = resp.get("output") or resp.get("text") or str(resp)
        except Exception as e:
            st.error(f"模型1调用失败: {e}")
            st.stop()
        st.success("模型1完成。下面显示分步结果（若为JSON会尝试解析）。")
        st.code(text_out[:2000])
        parsed = safe_parse_json_from_text(text_out)
        if parsed:
            st.write("解析出的结构化结果：")
            st.json(parsed)
            st.session_state["steps_result"] = parsed
        else:
            st.session_state["steps_result_raw"] = text_out
            st.session_state["steps_result"] = {"raw": text_out}

# If we already have steps_result in session_state, allow sending to model2
steps_result = st.session_state.get("steps_result")
if not steps_result:
    st.info("请先运行模型1以生成 steps (Run Model 1 first to get steps).")
    st.stop()

# Prepare input for model2
prompt2 = config.get("prompt2", "")
# If steps_result is dict with "raw", include raw text; otherwise dump json
if isinstance(steps_result, dict):
    input_for_model2 = prompt2 + "\n\n" + json.dumps(steps_result, ensure_ascii=False, indent=2)
else:
    input_for_model2 = prompt2 + "\n\n" + str(steps_result)

if st.button("提交给模型2：检出19种错误 (Submit to Model 2 - detect errors)"):
    with st.spinner("正在联系模型2..."):
        try:
            api_type = config.get("api_type", "openai")
            if api_type == "openai":
                messages = [{"role":"system","content":config.get("system_role", "You are an academic assistant.")},
                            {"role":"user","content": input_for_model2}]
                resp = call_openai_api(api_key, config["model2"]["name"], messages, api_base=config.get("openai_api_base","https://api.openai.com/v1"))
                text_out2 = resp["choices"][0]["message"]["content"]
            else:
                payload = {"input": input_for_model2, "model": config["model2"]["name"]}
                resp = call_custom_api(config["model2"]["endpoint"], api_key, payload)
                text_out2 = resp.get("output") or resp.get("text") or str(resp)
        except Exception as e:
            st.error(f"模型2调用失败: {e}")
            st.stop()
        st.success("模型2完成。下面显示结果（若为JSON会尝试解析）。")
        st.code(text_out2[:3000])
        parsed2 = safe_parse_json_from_text(text_out2)
        if parsed2:
            st.session_state["errors_result"] = parsed2
        else:
            # fallback: attempt to build a structure: if model returned lines "ERROR_NAME: yes/no ... locations"
            st.session_state["errors_result_raw"] = text_out2
            st.session_state["errors_result"] = {"raw": text_out2}

# Now show detected errors (expecting a dict mapping error_name -> {found:bool, instances:[{loc, excerpt, explain, suggestion}]})
errors_result = st.session_state.get("errors_result")
if not errors_result:
    st.info("请先运行模型2以检测错误 (Run Model 2 to detect errors).")
    st.stop()

st.header("检测到的写作问题 / Detected issues")
errors_list = config.get("errors", [])
# If errors_result is structured with keys, use it; otherwise try to align with config list
if isinstance(errors_result, dict) and any(k in errors_result for k in errors_list):
    structured = True
else:
    structured = False

# Ensure a storage for per-error student edits and timing
if "edits" not in st.session_state:
    st.session_state["edits"] = {}
if "timers" not in st.session_state:
    st.session_state["timers"] = {}

def start_timer(key):
    st.session_state["timers"][key] = {"start": time.time(), "end": None}

def stop_timer(key):
    if key in st.session_state["timers"] and st.session_state["timers"][key]["end"] is None:
        st.session_state["timers"][key]["end"] = time.time()

def timer_duration(key):
    t = st.session_state["timers"].get(key)
    if not t:
        return None
    end = t["end"] or time.time()
    return end - t["start"]

for err_name in (errors_list if errors_list else list(errors_result.keys())):
    # determine whether error exists
    if structured:
        info = errors_result.get(err_name, {})
    else:
        # try to search in raw text
        raw = errors_result.get("raw","")
        found = "yes" if err_name.lower() in raw.lower() else "no"
        info = {"found": found, "instances": []}
    found_flag = info.get("found") or info.get("exists") or (info.get("instances") and len(info.get("instances"))>0)
    with st.expander(f"{err_name} — 可能存在: {bool(found_flag)}"):
        # start timer when expanded
        if f"timer_started_{err_name}" not in st.session_state:
            # mark as started
            start_timer(err_name)
            st.session_state[f"timer_started_{err_name}"] = True

        instances = info.get("instances") or []
        if not instances and "raw" in info:
            instances = [{"loc":"unknown","excerpt": info["raw"], "explain":"Model output (raw)","suggestion":""}]
        if not instances:
            st.write("模型没有给出具体实例 (no instances provided).")
            st.write(info)
        for i, inst in enumerate(instances):
            st.markdown(f"**实例 {i+1}（位置：{inst.get('loc','unknown')})**")
            st.write("片段/Excerpt:")
            st.text_area(f"excerpt_{err_name}_{i}", inst.get("excerpt",""), height=120)
            st.write("解释 / Why this is an issue (personalized):")
            st.text_area(f"explain_{err_name}_{i}", inst.get("explain",""), height=100)
            st.write("AI 建议 / Suggestion:")
            suggestion = st.text_area(f"suggest_{err_name}_{i}", inst.get("suggestion",""), height=120)
            # Provide an editor for student to modify the entire paper or just the excerpt.
            st.write("在下方编辑论文（整个论文）以修改该问题。修改后点“提交修改”进行检测。")
            edited_full = st.text_area(f"editor_full_{err_name}_{i}", value=st.session_state.get("current_full_text", student_text), height=300)
            if st.button(f"提交修改 - {err_name} - 实例 {i+1}"):
                # compute edit ops
                ops = word_level_edit_ops(student_text, edited_full)
                st.session_state["edits"].setdefault(err_name, {}).setdefault(f"instance_{i}", []).append({
                    "timestamp": datetime.utcnow().isoformat(),
                    "edited_text_head": edited_full[:200],
                    "ops": ops
                })
                st.session_state["current_full_text"] = edited_full
                # Now call model2 again to check this specific issue (we will reuse prompt2 and include indicator that this is a revision)
                check_prompt = config.get("prompt2_check_template", "请判断以下修订是否修复了指定的问题：\n\nError: {error}\n\nOriginal excerpt:\n{orig}\n\nEdited full text:\n{edited}")
                filled = check_prompt.format(error=err_name, orig=inst.get("excerpt",""), edited=edited_full)
                with st.spinner("正在用模型2复检修改..."):
                    try:
                        api_type = config.get("api_type", "openai")
                        if api_type == "openai":
                            messages = [{"role":"system","content":config.get("system_role","You are an academic assistant.")},
                                        {"role":"user","content": filled}]
                            resp = call_openai_api(api_key, config["model2"]["name"], messages, api_base=config.get("openai_api_base","https://api.openai.com/v1"))
                            check_text = resp["choices"][0]["message"]["content"]
                        else:
                            payload = {"input": filled, "model": config["model2"]["name"]}
                            resp = call_custom_api(config["model2"]["endpoint"], api_key, payload)
                            check_text = resp.get("output") or resp.get("text") or str(resp)
                    except Exception as e:
                        st.error(f"复检失败: {e}")
                        check_text = f"复检失败: {e}"
                    st.write("复检结果（模型回复原文）:")
                    st.text_area(f"check_out_{err_name}_{i}", check_text, height=200)
                    # simple heuristic: if model mentions "fixed" or "resolved", mark success
                    ok = any(token in check_text.lower() for token in ["fixed","resolved","correct","已修复","不再","成功"])
                    st.write("模型判断是否修复：", ok)
                    if ok:
                        stop_timer(err_name)
                        st.success("模型认为该问题已被修复。计时已停止。")
        # controls to give up / finish
        if st.button(f"完成或放弃该问题：{err_name}"):
            stop_timer(err_name)
            st.write("用时 (s):", timer_duration(err_name))

# After student finishes all edits, show download button to produce zip
st.header("导出结果 / Export results")
if st.button("生成并下载压缩包 (Generate ZIP of session)"):
    # create a zip with required content
    mem_zip = io.BytesIO()
    with zipfile.ZipFile(mem_zip, mode="w") as zf:
        # original paper
        zf.writestr(f"{student_id or 'unknown'}_{student_name or 'unknown'}_original.txt", student_text)
        # steps result
        zf.writestr("steps_result.json", json.dumps(st.session_state.get("steps_result",{}), ensure_ascii=False, indent=2))
        # errors result
        zf.writestr("errors_result.json", json.dumps(st.session_state.get("errors_result",{}), ensure_ascii=False, indent=2))
        # edits
        zf.writestr("edits.json", json.dumps(st.session_state.get("edits",{}), ensure_ascii=False, indent=2))
        # timers
        zf.writestr("timers.json", json.dumps(st.session_state.get("timers",{}), ensure_ascii=False, indent=2))
        # conversation raw outputs if present
        if "steps_result_raw" in st.session_state:
            zf.writestr("steps_result_raw.txt", st.session_state["steps_result_raw"])
        if "errors_result_raw" in st.session_state:
            zf.writestr("errors_result_raw.txt", st.session_state["errors_result_raw"])
        # current full text
        zf.writestr("final_paper.txt", st.session_state.get("current_full_text", student_text))
    mem_zip.seek(0)
    st.download_button("下载压缩包 (Download ZIP)", data=mem_zip.read(), file_name=f"{student_id or 'unknown'}_{student_name or 'unknown'}_paperassist.zip")
    st.success("压缩包已生成。")
