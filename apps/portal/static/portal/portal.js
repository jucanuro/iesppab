/* Portal IESPP ABL: interacciones sin dependencias. */
(() => {
  "use strict";
  const d = document, raiz = d.documentElement;
  const $ = (s, c = d) => c.querySelector(s), $$ = (s, c = d) => [...c.querySelectorAll(s)];
  const quieto = matchMedia("(prefers-reduced-motion: reduce)").matches;
  raiz.classList.add("js");

  /* Titulares: cada palabra sube por separado. */
  $$("[data-palabras]").forEach((h) => {
    let i = 0;
    const esc = (t) => t.replace(/&/g, "&amp;").replace(/</g, "&lt;");
    h.innerHTML = esc(h.textContent.trim()).split(/\s+/)
      .map((p) => `<span class="pal"><span style="--i:${i++}">${p}</span></span>`).join(" ");
  });

  /* Cabecera sólida, barra de progreso y botón subir. */
  const cab = $("#cabecera"), barra = $("#progreso"), subir = $("#subir");
  /* En la portada el doble menú se ve arriba; al bajar cede el lugar al riel lateral. */
  const esPortada = d.body.classList.contains("portada") && !!$("#barra-sup");
  const umbral = esPortada ? 44 : 30;
  const riel = $("#riel");
  let ultimoY = scrollY, tonoPend = false;
  /* Tono del fondo detrás de un punto: oscuro si hay foto/video o el color es oscuro. */
  const lum = (t) => {
    const m = t.match(/rgba?\(([^)]+)\)/);
    if (!m) return null;
    const [r, g, b, a = 1] = m[1].split(/[ ,/]+/).filter(Boolean).map(Number);
    if (a < 0.5) return null;
    return (0.2126 * r + 0.7152 * g + 0.0722 * b) / 255;
  };
  const esOscuro = (x, y) => {
    const pila = d.elementsFromPoint(x, y).filter((el) => !el.closest(".riel, .riel-der"));
    for (const el of pila) {
      if (/^(VIDEO|IMG|IFRAME)$/.test(el.tagName)) return true;
      const cs = getComputedStyle(el);
      if (cs.backgroundImage.includes("url(")) return true;
      const g = cs.backgroundImage !== "none" ? lum(cs.backgroundImage) : null;
      if (g !== null) return g < 0.55;
      const c = lum(cs.backgroundColor);
      if (c !== null) return c < 0.55;
    }
    return false;
  };
  const pintarRiel = () => {
    tonoPend = false;
    const izq = riel && d.body.classList.contains("riel-ver") ? $$(".riel-asa, .riel-lista > a", riel) : [];
    [...izq, ...$$("#riel-der > a")].forEach((b) => {
      const r = b.getBoundingClientRect();
      if (!r.width || getComputedStyle(b).visibility === "hidden") return;
      const osc = esOscuro(r.left + r.width / 2, r.top + r.height / 2);
      b.classList.toggle("en-oscuro", osc);
      b.classList.toggle("en-claro", !osc);
    });
  };
  /* En celular y tableta el riel es una pestaña: se abre con la asa y se cierra al tocar fuera o con Escape. */
  const asa = riel && $(".riel-asa", riel);
  const plegarRiel = (abrir) => {
    if (!asa) return;
    riel.classList.toggle("abierto", abrir);
    asa.setAttribute("aria-expanded", abrir ? "true" : "false");
    setTimeout(tonoRiel, 480);
  };
  if (asa) {
    asa.addEventListener("click", () => plegarRiel(!riel.classList.contains("abierto")));
    d.addEventListener("click", (e) => { if (!riel.contains(e.target)) plegarRiel(false); });
    d.addEventListener("keydown", (e) => { if (e.key === "Escape") plegarRiel(false); });
  }
  const tonoRiel = () => { if (!tonoPend) { tonoPend = true; requestAnimationFrame(pintarRiel); } };
  const enScroll = () => {
    const y = scrollY, max = raiz.scrollHeight - innerHeight;
    const abierto = d.body.classList.contains("menu-abierto");
    cab.classList.toggle("solida", y > umbral || abierto);
    d.body.classList.toggle("riel-ver", !esPortada || y > umbral);
    tonoRiel();
    cab.style.setProperty("--avance", max > 0 ? y / max : 0);
    ultimoY = y;
    if (barra) barra.style.transform = `scaleX(${max > 0 ? y / max : 0})`;
    subir.classList.toggle("ver", y > 700);
  };
  addEventListener("scroll", enScroll, { passive: true });
  addEventListener("resize", tonoRiel);
  addEventListener("load", tonoRiel);
  enScroll();
  subir.addEventListener("click", () => scrollTo({ top: 0, behavior: quieto ? "auto" : "smooth" }));

  /* Menú móvil y acordeón. */
  const menu = $("#menu"), ham = $("#hamburguesa");
  ham.addEventListener("click", () => {
    const ab = menu.classList.toggle("abierto");
    d.body.classList.toggle("menu-abierto", ab);
    ham.setAttribute("aria-expanded", ab);
    ham.classList.toggle("x", ab);
    enScroll();
  });
  const muelle = $("#muelle-menu");
  muelle && muelle.addEventListener("click", () => ham.click());
  $$(".menu-item.tiene-sub > .menu-tab").forEach((a) => a.addEventListener("click", (e) => {
    if (!matchMedia("(max-width:1180px)").matches) return;
    e.preventDefault();
    const ya = a.parentElement.classList.contains("abierto");
    $$(".menu-item.abierto").forEach((x) => x.classList.remove("abierto"));
    a.parentElement.classList.toggle("abierto", !ya);
  }));

  /* Indicador que se desliza bajo la pestaña activa del menú. */
  const lista = $(".menu-lista"), ind = $(".menu-indicador");
  if (lista && ind) {
    const mover = (tab) => {
      if (matchMedia("(max-width:1180px)").matches) return;
      const r = tab.getBoundingClientRect(), b = (ind.offsetParent || lista).getBoundingClientRect();
      ind.style.width = r.width + "px";
      ind.style.transform = `translateX(${r.left - b.left}px)`;
      ind.classList.add("ver");
    };
    $$(".menu-tab", lista).forEach((t) => {
      t.addEventListener("pointerenter", () => mover(t));
      t.addEventListener("focus", () => mover(t));
    });
    lista.addEventListener("pointerleave", () => ind.classList.remove("ver"));
  }

  /* Razones: el panel señalado se expande. */
  $$(".razon").forEach((r) => {
    const act = () => { $$(".razon").forEach((x) => x.classList.toggle("activa", x === r)); };
    r.addEventListener("pointerenter", act); r.addEventListener("focus", act); r.addEventListener("click", act);
  });

  /* Anillos de porcentaje. */
  const anillos = $$(".anillo");
  const llenar = (a) => {
    const p = a.dataset.porcentaje;
    const c = $(".anillo-valor", a);
    c.style.strokeDashoffset = p !== undefined ? 100 - +p : 0;
    a.classList.add("lleno");
  };
  if ("IntersectionObserver" in window && !quieto) {
    const ioA = new IntersectionObserver((ents) => ents.forEach((en) => {
      if (en.isIntersecting) { setTimeout(() => llenar(en.target), 200); ioA.unobserve(en.target); }
    }), { threshold: 0.5 });
    anillos.forEach((a) => ioA.observe(a));
  } else anillos.forEach(llenar);

  /* Revelado al entrar en pantalla. */
  if ("IntersectionObserver" in window && !quieto) {
    const io = new IntersectionObserver((ents) => ents.forEach((en) => {
      if (en.isIntersecting) { en.target.classList.add("visto"); io.unobserve(en.target); }
    }), { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
    $$("[data-revelar], .sec-cab").forEach((el) => io.observe(el));
  } else {
    $$("[data-revelar], .sec-cab").forEach((el) => el.classList.add("visto"));
  }

  /* Contadores. */
  const contar = (el) => {
    const fin = +el.dataset.contar, t0 = performance.now(), dur = 1800;
    const paso = (t) => {
      const k = Math.min(1, (t - t0) / dur), e = 1 - Math.pow(1 - k, 4);
      el.textContent = Math.round(fin * e).toLocaleString("es-PE");
      if (k < 1) requestAnimationFrame(paso);
    };
    requestAnimationFrame(paso);
  };
  if (!quieto && "IntersectionObserver" in window) {
    const ioC = new IntersectionObserver((ents) => ents.forEach((en) => {
      if (en.isIntersecting) { contar(en.target); ioC.unobserve(en.target); }
    }), { threshold: 0.6 });
    $$("[data-contar]").forEach((el) => { el.textContent = "0"; ioC.observe(el); });
  }

  /* Foco que sigue al cursor y botones magnéticos (solo con ratón). */
  if (matchMedia("(hover:hover) and (pointer:fine)").matches && !quieto) {
    $$(".foco").forEach((el) => el.addEventListener("pointermove", (e) => {
      const r = el.getBoundingClientRect();
      el.style.setProperty("--mx", `${e.clientX - r.left}px`);
      el.style.setProperty("--my", `${e.clientY - r.top}px`);
    }));
    $$(".iman").forEach((el) => {
      el.addEventListener("pointermove", (e) => {
        const r = el.getBoundingClientRect();
        el.style.transform = `translate(${(e.clientX - r.left - r.width / 2) * 0.18}px,${(e.clientY - r.top - r.height / 2) * 0.3}px)`;
      });
      el.addEventListener("pointerleave", () => { el.style.transform = ""; });
    });
  }

  /* Hero: diapositivas automáticas con parallax. */
  const hero = $("#hero");
  if (hero) {
    const slides = $$(".hero-slide", hero), tabs = $$(".hero-indices button", hero);
    const DUR = 7000;
    let act = 0, tm;
    const ir = (n) => {
      act = (n + slides.length) % slides.length;
      slides.forEach((s, i) => s.classList.toggle("activa", i === act));
      tabs.forEach((t, i) => {
        t.classList.remove("activa"); void t.offsetWidth; // reinicia la barra
        t.classList.toggle("activa", i === act);
      });
      $$("video", hero).forEach((v, i) => { try { v.closest(".hero-slide").classList.contains("activa") ? v.play() : v.pause(); } catch (_) {} });
      programar();
    };
    const programar = () => { clearTimeout(tm); if (slides.length > 1 && !quieto) tm = setTimeout(() => ir(act + 1), DUR); };
    hero.style.setProperty("--dur", DUR + "ms");
    tabs.forEach((t) => t.addEventListener("click", () => ir(+t.dataset.ir)));
    hero.addEventListener("pointerenter", () => { clearTimeout(tm); hero.classList.add("pausado"); });
    hero.addEventListener("pointerleave", () => { hero.classList.remove("pausado"); programar(); });
    let x0 = null;
    hero.addEventListener("touchstart", (e) => { x0 = e.touches[0].clientX; }, { passive: true });
    hero.addEventListener("touchend", (e) => {
      if (x0 === null) return;
      const dx = e.changedTouches[0].clientX - x0;
      if (Math.abs(dx) > 50) ir(act + (dx < 0 ? 1 : -1));
      x0 = null;
    });
    programar();
    const pausa = $("#hero-pausa"), videos = $$("video", hero);
    if (pausa && videos.length) {
      let parado = quieto;
      const aplicar = () => {
        videos.forEach((v) => { if (parado) v.pause(); else if (v.closest(".activa")) v.play().catch(() => {}); });
        pausa.classList.toggle("parado", parado);
        pausa.setAttribute("aria-label", parado ? "Reproducir video" : "Pausar video");
      };
      pausa.hidden = false;
      pausa.addEventListener("click", () => { parado = !parado; aplicar(); });
      aplicar();
    }
    if (!quieto) addEventListener("scroll", () => {
      const y = Math.min(scrollY, innerHeight);
      $$(".hero-texto", hero).forEach((t) => { t.style.transform = `translateY(${y * 0.25}px)`; t.style.opacity = 1 - y / (innerHeight * 0.9); });
    }, { passive: true });
  }

  /* Recorrido: el paso visible cambia la foto fija. */
  const rec = $("#recorrido");
  if (rec && "IntersectionObserver" in window) {
    const pasos = $$(".paso", rec), fotos = $$(".recorrido-foto", rec), n = $("#paso-n");
    const io = new IntersectionObserver((ents) => ents.forEach((en) => {
      if (!en.isIntersecting) return;
      const k = +en.target.dataset.paso;
      pasos.forEach((p, i) => p.classList.toggle("activo", i === k));
      fotos.forEach((f, i) => f.classList.toggle("activa", i === k));
      if (n) n.textContent = String(k + 1).padStart(2, "0");
    }), { rootMargin: "-45% 0px -45% 0px" });
    pasos.forEach((p) => io.observe(p));
  }

  /* Capas: abrir/cerrar con foco y Escape. */
  let ultimoFoco = null;
  const abrir = (id) => {
    const c = $("#" + id); if (!c) return;
    ultimoFoco = d.activeElement; c.hidden = false; d.body.style.overflow = "hidden";
    const f = $("input, button", c); f && f.focus();
  };
  const cerrar = (c) => {
    c.hidden = true; d.body.style.overflow = "";
    $$(".mensaje-video iframe, .mensaje-video video", c).forEach((v) => v.remove());
    ultimoFoco && ultimoFoco.focus();
    if (location.hash === "#" + c.id) history.replaceState(null, "", location.pathname + location.search);
  };
  $$("[data-abrir]").forEach((b) => b.addEventListener("click", () => abrir(b.dataset.abrir)));
  $$(".capa").forEach((c) => {
    c.addEventListener("click", (e) => { if (e.target === c || e.target.closest("[data-cerrar]")) cerrar(c); });
  });
  addEventListener("keydown", (e) => {
    if (e.key === "Escape") $$(".capa:not([hidden])").forEach(cerrar);
    if (e.key === "/" && !/input|textarea/i.test(d.activeElement.tagName)) { e.preventDefault(); abrir("buscador"); }
  });
  d.addEventListener("click", (e) => {
    const a = e.target.closest('a[href$="#mensaje"]');
    if (a) { e.preventDefault(); menu.classList.remove("abierto"); d.body.classList.remove("menu-abierto"); abrir("mensaje"); }
  });
  if (location.hash === "#mensaje") abrir("mensaje");

  /* Video del mensaje de la dirección. */
  const mv = $(".mensaje-video");
  mv && mv.addEventListener("click", (e) => {
    if (!e.target.closest(".play")) return;
    if (mv.dataset.video) {
      const v = d.createElement("video");
      v.src = mv.dataset.video; v.controls = true; v.autoplay = true; v.playsInline = true;
      mv.appendChild(v);
    } else if (mv.dataset.youtube) {
      const f = d.createElement("iframe");
      f.src = mv.dataset.youtube; f.allow = "autoplay; encrypted-media; picture-in-picture"; f.allowFullscreen = true;
      f.title = "Mensaje de la dirección";
      mv.appendChild(f);
    }
  });

  /* Directorio: filtro por grupo, búsqueda y ficha. */
  const dirGrupos = $$(".dir-grupo");
  if (dirGrupos.length) {
    const q = $("#dir-q"), vacio = $("#dir-vacio"), botones = $$(".dir-filtros button");
    const llano = (t) => t.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    let grupo = "";
    const filtrar = () => {
      const texto = llano(q.value.trim());
      let total = 0;
      dirGrupos.forEach((g) => {
        let n = 0;
        $$(".persona", g).forEach((p) => {
          const ok = (!grupo || g.dataset.grupo === grupo) && llano(p.dataset.texto).includes(texto);
          p.hidden = !ok;
          if (ok) { n++; p.classList.add("visto"); }
        });
        g.hidden = n === 0;
        g.classList.toggle("filtrado", !!texto);
        total += n;
      });
      vacio.hidden = total > 0;
    };
    botones.forEach((b) => b.addEventListener("click", () => {
      grupo = b.dataset.grupo;
      botones.forEach((x) => { x.classList.toggle("activo", x === b); x.setAttribute("aria-pressed", x === b); });
      filtrar();
    }));
    q.addEventListener("input", filtrar);
    const cuerpo = $("#ficha-cuerpo");
    $$(".persona-boton").forEach((b) => b.addEventListener("click", () => {
      const p = b.closest(".persona");
      const foto = $(".persona-foto", b).cloneNode(true);
      const info = d.createElement("div");
      info.className = "ficha-info";
      const grupoNombre = $("h2", p.closest(".dir-grupo")).textContent;
      const et = d.createElement("span"); et.className = "eyebrow"; et.textContent = grupoNombre;
      const h = d.createElement("h3"); h.textContent = $("b", b).textContent;
      const c = d.createElement("small"); c.textContent = $("small", b).textContent;
      info.append(et, h, c, $("template", p).content.cloneNode(true));
      cuerpo.className = "ficha-cuerpo " + [...p.classList].find((x) => x.startsWith("tono-"));
      cuerpo.replaceChildren(foto, info);
      abrir("ficha");
    }));
  }

  /* Visor de galería. */
  const items = $$("[data-visor]"), visor = $("#visor");
  if (items.length && visor) {
    let k = 0;
    const img = $("img", visor), cap = $("figcaption", visor);
    const pintar = () => {
      const it = items[k];
      img.src = it.dataset.visor; img.alt = it.dataset.titulo;
      cap.innerHTML = `${it.dataset.titulo}${it.dataset.desc ? `<small>${it.dataset.desc}</small>` : ""}`;
      img.style.animation = "none"; void img.offsetWidth; img.style.animation = "";
    };
    items.forEach((it, i) => it.addEventListener("click", () => { k = i; pintar(); abrir("visor"); }));
    $(".ant", visor).addEventListener("click", () => { k = (k - 1 + items.length) % items.length; pintar(); });
    $(".sig", visor).addEventListener("click", () => { k = (k + 1) % items.length; pintar(); });
    addEventListener("keydown", (e) => {
      if (visor.hidden) return;
      if (e.key === "ArrowRight") $(".sig", visor).click();
      if (e.key === "ArrowLeft") $(".ant", visor).click();
    });
  }

  /* Nombre del PDF elegido en mesa de partes. */
  const adj = $("#f-adj");
  adj && adj.addEventListener("change", () => { $("#f-adj-nombre").textContent = adj.files[0] ? adj.files[0].name : "Arrastra o haz clic para elegir"; });
})();
