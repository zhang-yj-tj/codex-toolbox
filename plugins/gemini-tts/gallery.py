"""Render a self-contained local index. Public audio loads only on playback."""
from pathlib import Path

from voice_catalog import find_voices, SAMPLES

PAGE = """<!doctype html>
<html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<meta name="referrer" content="no-referrer">
<title>配音试听室 · Google 公开语音示例</title>
<style>
body{font:16px/1.55 system-ui,sans-serif;color:#182c2c;background:#f5f6f2;margin:0}
main{max-width:1024px;margin:auto;padding:32px 5%}
h1,h2,p{margin:0 0 12px}h1{font-size:34px;letter-spacing:-1px}h2{margin-top:30px;font-size:22px}
p,small{color:#465c57}a{color:#0b6150}input{font:inherit;border:1px solid #80948f;
padding:10px 14px;border-radius:8px;width:min(95%,420px);background:white}
section{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(286px,100%),1fr));gap:12px}
article{background:white;padding:16px;border-radius:12px;border:1px solid #dae1da}
strong{display:block;font-size:18px}audio{width:100%;display:block;height:40px;margin-top:10px}
article[hidden],div[hidden]{display:none}#demos article{border-top:3px solid #227b65}
@media(min-width:740px){#demos{grid-template-columns:1fr 1fr}}
</style>
<main><h1>配音试听室</h1>
<p>点击播放时才连接 Google 读取公开样本。无需登录或提交台词。页面展示 Google 公开示例，3.8 模型的实际表现可能不同。</p>
<input type="search" aria-label="搜索音色" placeholder="搜索音色或风格，例如 Kore、温暖、解说">
<p id="empty" role="status" hidden>没有匹配的音色。试试更短的关键词。</p>
<div><h2>Gemini 历代模型演示 · 4 条</h2><section id="demos">@DEMOS@</section></div>
<div><h2>Chirp 3 HD 参考音 · 30 个预设</h2><p>这些同名音色来自另一款语音模型，音质和语气可能与 Gemini 配音不同。</p>
<section>@REFERENCES@</section></div>
<p><a href="@SOURCE@">查看 Google 官方样本和演示原文</a></p></main>
<script>
document.addEventListener('play',e=>{
  document.querySelectorAll('audio').forEach(a=>{if(a!==e.target)a.pause()})
},true)
document.querySelector('input').addEventListener('input',e=>{
  const query=e.target.value.toLowerCase().trim()
  for(const row of document.querySelectorAll('article')){
    row.hidden=!row.textContent.toLowerCase().includes(query)
    if(row.hidden)row.querySelector('audio').pause()
  }
  for(const group of document.querySelectorAll('main>div')){
    group.hidden=!group.querySelector('article:not([hidden])')
  }
  document.querySelector('#empty').hidden=!!document.querySelector('article:not([hidden])')
})
</script></html>"""


def render():
    def card(voice, label, url):
        return (f'<article><strong>{voice["name"]}</strong><small>{label}</small>'
                f'<audio controls preload="none" aria-label="{voice["name"]} {label}" src="{url}"></audio></article>')

    demos = []
    references = []
    labels = {"Callirrhoe": ["3.1 Flash · 轻松笑谈", "Pro · 愉快交谈"],
              "Kore": ["Flash · 快速播报"], "Aoede": ["Flash Lite · 兴奋祝贺"]}
    for voice in find_voices():
        for label, url in zip(labels.get(voice["name"], []), voice["gemini_demos"], strict=True):
            demos.append(card(voice, label, url))
        references.append(card(voice, voice["style_zh"] + " · " + voice["style"], voice["chirp3_hd_reference"]))
    return PAGE.replace("@DEMOS@", "".join(demos)).replace("@REFERENCES@", "".join(references)).replace("@SOURCE@", SAMPLES)


if __name__ == "__main__":
    Path(__file__).with_name("voices.html").write_text(render(), encoding="utf-8")
