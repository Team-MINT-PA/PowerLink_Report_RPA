# -*- coding: utf-8 -*-
"""로그인 — 3D 애니메이션 배경 + 로그인 카드.

구성
- 3D 장면은 st.components.v1.html(iframe) 안에서 three.js(WebGL)로 그린다. 가운데 와이어프레임
  코어(데이터)를 궤도 링(수집 봇)이 돌고, 바깥에 입자(광고 순위 점)가 떠 있다. 마우스를 따라
  카메라가 살짝 움직인다.
- 그 iframe 을 CSS 로 화면 전체에 고정해 '배경'으로 깔고, 로그인 폼은 Streamlit 기본 위젯으로
  그 위에 올린다. 그래서 로그인 확인은 파이썬(app/accounts.py)이 그대로 한다.

three.js 는 인터넷(CDN) 대신 static/vendor/ 에 둔 파일을 쓴다 — 회사망에서 CDN 이 막혀도
로그인 화면이 깨지지 않게. Streamlit 정적 서빙은 .js 를 text/plain + nosniff 로 내줘서
<script type="module" src> 로는 못 불러온다. 텍스트로 받아 Blob URL 로 import 한다.
그것도 안 되면 CDN, 그마저 안 되면 정적 그라데이션 배경만 남는다(로그인은 그대로 된다).
'동작 줄이기'를 켠 사람에게는 애니메이션을 멈춘다.
"""
from __future__ import annotations

import streamlit as st
import streamlit.components.v1 as components

import ui_parts as ui
from app import accounts

ss = st.session_state

SCENE = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;overflow:hidden;
  background:radial-gradient(ellipse at 30% 20%,#1b2433 0%,#0b0f16 55%,#07090d 100%)}
canvas{display:block}
</style></head><body><script type="module">
async function loadThree() {
  try {
    const src = await (await fetch("/app/static/vendor/three.module.min.js")).text();
    if (!src.includes("WebGLRenderer")) throw new Error("bad file");
    return await import(URL.createObjectURL(new Blob([src], {type: "text/javascript"})));
  } catch (e) {
    return await import("https://cdn.jsdelivr.net/npm/three@0.160.0/build/three.module.min.js");
  }
}
const THREE = await loadThree();
const reduce = matchMedia("(prefers-reduced-motion: reduce)").matches;
const renderer = new THREE.WebGLRenderer({antialias: true, alpha: true});
renderer.setPixelRatio(Math.min(devicePixelRatio, 2));
document.body.appendChild(renderer.domElement);
const scene = new THREE.Scene();
const camera = new THREE.PerspectiveCamera(55, 1, 0.1, 100);
camera.position.z = 7;

const core = new THREE.Mesh(new THREE.IcosahedronGeometry(1.6, 1),
  new THREE.MeshBasicMaterial({color: 0xff4b4b, wireframe: true, transparent: true, opacity: .55}));
const inner = new THREE.Mesh(new THREE.IcosahedronGeometry(1.0, 3),
  new THREE.MeshBasicMaterial({color: 0x2dd4bf, transparent: true, opacity: .18}));
scene.add(core, inner);

const rings = [2.4, 3.0, 3.6].map((r, i) => {
  const m = new THREE.Mesh(new THREE.TorusGeometry(r, 0.008, 8, 160),
    new THREE.MeshBasicMaterial({color: i % 2 ? 0x2dd4bf : 0xffffff, transparent: true, opacity: .25}));
  m.rotation.x = Math.PI / 2 + i * .35; m.rotation.y = i * .6; scene.add(m); return m;
});
// 링을 따라 도는 '봇' 점
const bots = rings.map((r, i) => {
  const b = new THREE.Mesh(new THREE.SphereGeometry(.05, 12, 12),
    new THREE.MeshBasicMaterial({color: i % 2 ? 0x2dd4bf : 0xff4b4b}));
  r.add(b); return {mesh: b, radius: r.geometry.parameters.radius, speed: .4 + i * .15};
});

const N = 900, pos = new Float32Array(N * 3);
for (let i = 0; i < N; i++) {
  const r = 4 + Math.random() * 8, t = Math.random() * Math.PI * 2, p = Math.acos(2 * Math.random() - 1);
  pos.set([r * Math.sin(p) * Math.cos(t), r * Math.sin(p) * Math.sin(t), r * Math.cos(p)], i * 3);
}
const pg = new THREE.BufferGeometry();
pg.setAttribute("position", new THREE.BufferAttribute(pos, 3));
const points = new THREE.Points(pg,
  new THREE.PointsMaterial({color: 0xcfd8e3, size: .03, transparent: true, opacity: .7}));
scene.add(points);

let mx = 0, my = 0;
parent.addEventListener?.("pointermove", e => {
  mx = e.clientX / parent.innerWidth - .5; my = e.clientY / parent.innerHeight - .5;
});
function resize() {
  const w = innerWidth, h = innerHeight;
  renderer.setSize(w, h, false);
  renderer.domElement.style.width = w + "px"; renderer.domElement.style.height = h + "px";
  camera.aspect = w / h; camera.updateProjectionMatrix();
}
addEventListener("resize", resize); resize();
const clock = new THREE.Clock();
(function loop() {
  const t = reduce ? 0 : clock.getElapsedTime();
  core.rotation.set(t * .15, t * .22, 0); inner.rotation.set(-t * .1, t * .12, 0);
  rings.forEach((r, i) => r.rotation.z = t * (.1 + i * .05) * (i % 2 ? -1 : 1));
  bots.forEach(b => b.mesh.position.set(Math.cos(t * b.speed) * b.radius, Math.sin(t * b.speed) * b.radius, 0));
  points.rotation.y = t * .02;
  camera.position.x += (mx * 1.2 - camera.position.x) * .03;
  camera.position.y += (-my * .8 - camera.position.y) * .03;
  camera.lookAt(0, 0, 0);
  renderer.render(scene, camera);
  if (!reduce) requestAnimationFrame(loop);
})();
</script></body></html>"""

# 3D iframe 을 화면 전체 배경으로 고정한다. 바로 앞 칸에 표식(span)을 두고, :has() 로
# '표식 다음 칸'의 iframe 만 고른다 — 다른 화면의 iframe 에는 영향이 없다.
st.markdown("""
<style>
[data-testid="stHeader"]{background:transparent}
.stApp{background:#07090d}
/* 로그인 화면에는 사이드바·여닫기 버튼·도구 막대를 두지 않는다. 같은 창에서 로그아웃하면
   직전 화면의 빈 사이드바 틀이 남아 3D 배경 왼쪽을 회색으로 가렸다(사이드바가 더 위에 그려진다). */
[data-testid="stSidebar"],[data-testid="stSidebarCollapsedControl"],
[data-testid="stSidebarCollapseButton"],[data-testid="stExpandSidebarButton"],
[data-testid="stToolbar"]{display:none!important}
[data-testid="stMain"]{margin-left:0!important}
.pl-login-foot{text-shadow:0 1px 6px rgba(0,0,0,.9)}
[data-testid="stElementContainer"]:has(#pl-login-bg) + [data-testid="stElementContainer"] iframe,
.element-container:has(#pl-login-bg) + .element-container iframe{
  position:fixed!important;inset:0!important;width:100vw!important;height:100vh!important;z-index:0;border:0}
.block-container{position:relative;z-index:1}
[data-testid="stForm"]{background:rgba(13,17,25,.66);backdrop-filter:blur(14px);-webkit-backdrop-filter:blur(14px);
  border:1px solid rgba(255,255,255,.12);border-radius:18px;padding:1.8rem 1.8rem 1.3rem;
  box-shadow:0 20px 60px rgba(0,0,0,.45)}
[data-testid="stForm"] label p{color:#cbd3dd!important}
.pl-login-head{color:#f5f7fa;margin-bottom:1.1rem}
.pl-login-head svg{height:22px;width:auto;margin-bottom:1rem}
.pl-login-head h2{font-size:1.55rem;font-weight:800;margin:0;padding:0;color:#f5f7fa}
.pl-login-head p{color:#9aa4b2;font-size:.9rem;margin:.3rem 0 0}
.pl-login-foot{color:#7d8794;font-size:.76rem;text-align:center;margin-top:1.1rem}
</style><span id="pl-login-bg"></span>
""", unsafe_allow_html=True)
components.html(SCENE, height=10)

st.markdown("<div style='height:14vh'></div>", unsafe_allow_html=True)
_, mid, _ = st.columns([1, 1.05, 1])
with mid.form("login"):
    st.markdown(ui.login_head_html(), unsafe_allow_html=True)
    uid = st.text_input("아이디", autocomplete="username")
    pw = st.text_input("비밀번호", type="password", autocomplete="current-password")
    if st.form_submit_button("로그인", type="primary", width="stretch"):
        role = accounts.authenticate(uid, pw)
        if role:
            ss["auth_user"], ss["auth_role"] = uid.strip(), role
            st.rerun()
        st.error("아이디 또는 비밀번호가 맞지 않습니다.")
mid.markdown(f'<p class="pl-login-foot">{ui.PRODUCT} v{ui.__version__} · 계정은 관리자에게 받으세요</p>',
             unsafe_allow_html=True)
