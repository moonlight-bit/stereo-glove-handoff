"""Bundle the offline hand view into the existing /pose.js asset."""
from pathlib import Path
root = Path(__file__).resolve().parent
def read(name):
    return (root / name).read_text(encoding='utf-8-sig')
entry = """
window.addEventListener('hashchange',()=>location.reload());
if (location.hash.split('?')[0]==='#hand') {
  handApp();
} else {
  const handLink=document.createElement('a');
  handLink.href='#hand';
  handLink.textContent='三维手部 ↗';
  handLink.style.cssText='color:#73ebcb;margin-left:20px';
  document.querySelector('body>p').append(handLink);
"""
(root/'pose.js').write_text("(()=>{\n" + "\n".join(read(n) for n in
    ['hand_math.js','hand_view.js','joint_filter.js','hand.js']) + entry + read('plate.js') + "\n}\n})();\n",encoding='utf-8')
