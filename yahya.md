/* ==========================================================================
   SEMAR — Theme Overrides (Task 3.0)
   إعادة تعريف الـ classes الأساسية اللي كانت في <style> القديم
   بستايل جديد أفضل، بيستخدم tokens.css الموجودة.
   Loaded AFTER store.css — عشان يغلب الـ legacy <style> اللي اتشال.
   ========================================================================== */

/* --------------------------------------------------------------------------
   1. NAVBAR / HEADER
   -------------------------------------------------------------------------- */
.site-header {
    background: rgba(255, 255, 255, 0.92);
    backdrop-filter: blur(12px);
    -webkit-backdrop-filter: blur(12px);
    border-bottom: 1px solid var(--color-border);
    position: sticky;
    top: 0;
    z-index: var(--z-sticky);
    box-shadow: var(--shadow-sm);
}

.navbar {
    max-inline-size: var(--container-main);
    margin-inline: auto;
    padding: var(--space-3) var(--space-6);
    display: flex;
    align-items: center;
    gap: var(--space-4);
}

.brand {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    font-size: var(--font-size-lg);
    font-weight: var(--font-weight-bold);
    color: var(--color-primary);
    text-decoration: none;
    transition: transform var(--transition-fast);
}
.brand:hover { text-decoration: none; transform: scale(1.02); }

.brand .logo-dot {
    inline-size: 38px;
    block-size: 38px;
    border-radius: var(--radius-md);
    background: linear-gradient(135deg, var(--color-primary) 0%, var(--color-accent) 100%);
    display: inline-flex;
    align-items: center;
    justify-content: center;
    color: #fff;
    font-size: var(--font-size-md);
    font-weight: var(--font-weight-bold);
    box-shadow: var(--shadow-sm);
}

.nav-links {
    display: flex;
    align-items: center;
    gap: var(--space-1);
    margin-inline-start: auto;
}

.nav-links a {
    color: var(--color-text-primary);
    padding: var(--space-2) var(--space-4);
    border-radius: var(--radius-md);
    font-weight: var(--font-weight-medium);
    font-size: var(--font-size-sm);
    text-decoration: none;
    transition: background var(--transition-fast), color var(--transition-fast);
}
.nav-links a:hover {
    background: var(--color-background);
    color: var(--color-primary);
    text-decoration: none;
}

.nav-actions {
    display: flex;
    align-items: center;
    gap: var(--space-2);
}

/* --------------------------------------------------------------------------
   2. BUTTONS
   -------------------------------------------------------------------------- */
.btn, button {
    display: inline-flex;
    align-items: center;
    justify-content: center;
    gap: var(--space-2);
    background: var(--color-primary);
    color: #fff;
    border: 1.5px solid transparent;
    padding: var(--space-3) var(--space-6);
    border-radius: var(--radius-md);
    cursor: pointer;
    font-family: inherit;
    font-size: var(--font-size-sm);
    font-weight: var(--font-weight-semibold);
    line-height: 1.4;
    text-decoration: none;
    transition: background var(--transition-fast),
                transform var(--transition-fast),
                box-shadow var(--transition-fast);
    box-shadow: var(--shadow-sm);
}
.btn:hover, button:hover {
    background: var(--color-primary-hover);
    text-decoration: none;
    box-shadow: var(--shadow-md);
}
.btn:active, button:active {
    background: var(--color-primary-active);
    transform: translateY(1px);
    box-shadow: var(--shadow-sm);
}

.btn.secondary {
    background: var(--color-text-secondary);
}
.btn.secondary:hover { background: var(--color-text-primary); }

.btn.outline {
    background: transparent;
    color: var(--color-primary);
    border-color: var(--color-primary);
    box-shadow: none;
}
.btn.outline:hover {
    background: var(--color-primary);
    color: #fff;
}

.btn.block { display: flex; width: 100%; text-align: center; }
.btn.sm { padding: var(--space-2) var(--space-4); font-size: var(--font-size-xs); }

/* --------------------------------------------------------------------------
   3. LAYOUT / TYPOGRAPHY
   -------------------------------------------------------------------------- */
main.container {
    max-inline-size: var(--container-main);
    margin-inline: auto;
    padding: var(--space-6) var(--space-6) var(--space-12);
    width: 100%;
}

h1, h2, h3, h4 {
    color: var(--color-primary);
    line-height: var(--line-height-tight);
    font-weight: var(--font-weight-bold);
}
h1 { font-size: var(--font-size-2xl); margin: 0 0 var(--space-4); }
h2 { font-size: var(--font-size-xl); margin: 0 0 var(--space-4); }
h3 { font-size: var(--font-size-md); margin: 0 0 var(--space-2); }
h4 { font-size: var(--font-size-base); margin: 0 0 var(--space-2); }

.section { margin-block: var(--space-8); }
.muted { color: var(--color-text-muted); }

/* --------------------------------------------------------------------------
   4. CARDS
   -------------------------------------------------------------------------- */
.card {
    background: var(--color-surface);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    padding: var(--space-6);
    box-shadow: var(--shadow-sm);
}

/* --------------------------------------------------------------------------
   5. GRIDS
   -------------------------------------------------------------------------- */
.grid { display: grid; gap: var(--space-6); }
.grid.products { grid-template-columns: repeat(auto-fill, minmax(220px, 1fr)); }
.grid.categories { grid-template-columns: repeat(auto-fill, minmax(160px, 1fr)); }

/* --------------------------------------------------------------------------
   6. PRODUCT CARD
   -------------------------------------------------------------------------- */
.product-card {
    background: var(--color-surface);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    overflow: hidden;
    box-shadow: var(--shadow-sm);
    display: flex;
    flex-direction: column;
    transition: transform var(--transition-base), box-shadow var(--transition-base);
}
.product-card:hover {
    box-shadow: var(--shadow-md);
    transform: translateY(-3px);
}
.product-card .thumb {
    aspect-ratio: 1 / 1;
    background: linear-gradient(135deg, var(--color-background) 0%, var(--color-success-surface) 100%);
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
}
.product-card .thumb img {
    inline-size: 100%;
    block-size: 100%;
    object-fit: cover;
    transition: transform var(--transition-base);
}
.product-card:hover .thumb img { transform: scale(1.05); }

.product-card .body {
    padding: var(--space-4);
    display: flex;
    flex-direction: column;
    gap: var(--space-1);
    flex: 1;
}
.product-card .price {
    color: var(--color-accent);
    font-weight: var(--font-weight-bold);
    font-size: var(--font-size-md);
    margin-block-start: auto;
}
.product-card .cat {
    color: var(--color-text-muted);
    font-size: var(--font-size-xs);
}

/* --------------------------------------------------------------------------
   7. CATEGORY CARD
   -------------------------------------------------------------------------- */
.category-card {
    background: var(--color-surface);
    border: 1px solid var(--color-border);
    border-radius: var(--radius-lg);
    padding: var(--space-4);
    text-align: center;
    font-weight: var(--font-weight-semibold);
    color: var(--color-text-primary);
    box-shadow: var(--shadow-sm);
    text-decoration: none;
    transition: transform var(--transition-base),
                box-shadow var(--transition-base),
                border-color var(--transition-base);
}
.category-card:hover {
    box-shadow: var(--shadow-md);
    transform: translateY(-2px);
    border-color: var(--color-primary-light);
    color: var(--color-primary);
    text-decoration: none;
}
.category-card .cat-name { display: block; }

/* --------------------------------------------------------------------------
   8. HERO (legacy — الصفحات اللي لسه بتستخدم .hero)
   -------------------------------------------------------------------------- */
.hero {
    background: linear-gradient(135deg, var(--color-primary) 0%, var(--color-primary-light) 100%);
    color: #fff;
    border-radius: var(--radius-xl);
    padding: var(--space-12) var(--space-8);
    box-shadow: var(--shadow-lg);
    position: relative;
    overflow: hidden;
}
.hero::after {
    content: "";
    position: absolute;
    inset-inline-end: -80px;
    top: -80px;
    inline-size: 280px;
    block-size: 280px;
    background: rgba(244, 162, 97, 0.3);
    border-radius: 50%;
    pointer-events: none;
}
.hero h1 {
    color: #fff;
    font-size: var(--font-size-3xl);
    max-inline-size: 640px;
    margin-block-end: var(--space-3);
}
.hero p {
    color: rgba(255, 255, 255, 0.9);
    font-size: var(--font-size-md);
    max-inline-size: 560px;
    margin: 0 0 var(--space-6);
}
.hero .btn {
    background: #fff;
    color: var(--color-primary);
}
.hero .btn:hover { background: var(--color-background); }

/* --------------------------------------------------------------------------
   9. TABLES
   -------------------------------------------------------------------------- */
table {
    inline-size: 100%;
    border-collapse: collapse;
    background: var(--color-surface);
    border-radius: var(--radius-lg);
    overflow: hidden;
    box-shadow: var(--shadow-sm);
    margin-block: var(--space-4);
}
th, td {
    padding: var(--space-3) var(--space-4);
    text-align: right;
    border-bottom: 1px solid var(--color-border);
    vertical-align: middle;
    font-size: var(--font-size-sm);
}
thead th {
    background: var(--color-background);
    color: var(--color-primary);
    font-weight: var(--font-weight-bold);
    font-size: var(--font-size-sm);
}
tbody tr:last-child td { border-bottom: none; }
tbody tr { transition: background var(--transition-fast); }
tbody tr:hover { background: var(--color-background); }

/* --------------------------------------------------------------------------
   10. FORMS
   -------------------------------------------------------------------------- */
form { margin: 0; }

label {
    display: block;
    margin-block-start: var(--space-3);
    margin-block-end: var(--space-1);
    font-weight: var(--font-weight-semibold);
    font-size: var(--font-size-sm);
    color: var(--color-text-primary);
}

input, select, textarea {
    inline-size: 100%;
    padding: var(--space-3) var(--space-4);
    border: 1.5px solid var(--color-border);
    border-radius: var(--radius-md);
    font-family: inherit;
    font-size: var(--font-size-base);
    background: var(--color-surface);
    color: var(--color-text-primary);
    transition: border-color var(--transition-fast), box-shadow var(--transition-fast);
}
input:focus, select:focus, textarea:focus {
    outline: none;
    border-color: var(--color-primary);
    box-shadow: 0 0 0 3px rgba(45, 106, 79, 0.15);
}
input::placeholder, textarea::placeholder { color: var(--color-text-muted); }

.inline-form { display: inline; }
.field { margin-block-end: var(--space-2); }
.form-narrow { max-inline-size: 480px; }

/* --------------------------------------------------------------------------
   11. ALERTS
   -------------------------------------------------------------------------- */
.alert {
    background: var(--color-danger-surface);
    color: var(--color-danger);
    padding: var(--space-3) var(--space-4);
    border-radius: var(--radius-md);
    margin-block-end: var(--space-4);
    border: 1px solid #f5c6c2;
    font-size: var(--font-size-sm);
}
.empty {
    text-align: center;
    color: var(--color-text-muted);
    padding: var(--space-12) var(--space-4);
}

/* --------------------------------------------------------------------------
   12. AUTH (legacy)
   -------------------------------------------------------------------------- */
.auth-wrap { max-inline-size: 440px; margin: var(--space-8) auto; }
.auth-wrap .card h1 { text-align: center; }
.divider {
    text-align: center;
    color: var(--color-text-muted);
    margin: var(--space-6) 0 var(--space-3);
    position: relative;
}
.google-btn { display: block; text-align: center; width: 100%; }

/* --------------------------------------------------------------------------
   13. FOOTER
   -------------------------------------------------------------------------- */
.site-footer {
    background: var(--color-primary);
    color: rgba(255, 255, 255, 0.85);
    margin-block-start: var(--space-12);
    padding: var(--space-8) var(--space-6) var(--space-6);
}
.footer-inner {
    max-inline-size: var(--container-main);
    margin-inline: auto;
    display: grid;
    grid-template-columns: 1.4fr 1fr 1fr;
    gap: var(--space-8);
}
.footer-inner h4 {
    color: #fff;
    margin: 0 0 var(--space-3);
    font-size: var(--font-size-base);
    font-weight: var(--font-weight-bold);
}
.footer-inner p {
    margin: 0;
    font-size: var(--font-size-sm);
    line-height: var(--line-height-relaxed);
}
.footer-inner a {
    color: rgba(255, 255, 255, 0.85);
    display: block;
    padding: var(--space-1) 0;
    font-size: var(--font-size-sm);
    text-decoration: none;
    transition: color var(--transition-fast);
}
.footer-inner a:hover { color: #fff; text-decoration: none; }

.footer-bottom {
    max-inline-size: var(--container-main);
    margin: var(--space-8) auto 0;
    padding-block-start: var(--space-4);
    border-top: 1px solid rgba(255, 255, 255, 0.15);
    color: rgba(255, 255, 255, 0.7);
    font-size: var(--font-size-xs);
    text-align: center;
}

/* --------------------------------------------------------------------------
   14. RESPONSIVE
   -------------------------------------------------------------------------- */
@media (max-width: 1024px) {
    .navbar { padding: var(--space-3) var(--space-4); }
    .footer-inner { grid-template-columns: 1fr; gap: var(--space-6); }
}

@media (max-width: 760px) {
    .navbar {
        padding: var(--space-3) var(--space-4);
        flex-wrap: wrap;
    }
    .nav-links { order: 3; width: 100%; margin-inline-start: 0; justify-content: center; flex-wrap: wrap; }
    .hero { padding: var(--space-8) var(--space-4); }
    .hero h1 { font-size: var(--font-size-xl); }
    main.container { padding: var(--space-4) var(--space-4) var(--space-8); }
    h1 { font-size: var(--font-size-xl); }
    h2 { font-size: var(--font-size-lg); }
    .product-detail { grid-template-columns: 1fr !important; }
}

@media (max-width: 480px) {
    .navbar { gap: var(--space-2); }
    .brand { font-size: var(--font-size-base); }
    .brand .logo-dot { inline-size: 32px; block-size: 32px; font-size: var(--font-size-sm); }
    .grid.products { grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); }
    .grid.categories { grid-template-columns: repeat(auto-fill, minmax(120px, 1fr)); }
    .btn { padding: var(--space-2) var(--space-4); font-size: var(--font-size-xs); }
}

@media (min-width: 1025px) {
    .product-detail {
        display: grid;
        grid-template-columns: 1fr 1.2fr;
        gap: var(--space-8);
        align-items: start;
    }
}

/* ==========================================================================
   SEMAR Brand Logo — Ultimate Large & Right Aligned
   تكبير أقصى + إزالة المسافات البيضاء + لزق الصورة في اليمين
   ========================================================================== */

.site-header .brand {
    display: inline-flex;
    align-items: center;
    justify-content: flex-start;
    flex: 0 0 auto;
    width: 320px;
    min-width: 320px;
    max-width: 320px;
    height: 120px;
    padding: 0;
    margin: 0;
    overflow: visible;
    text-decoration: none;
}

.site-header .brand-logo {
    display: block;
    width: 100%;
    height: 100%;
    max-width: none;
    max-height: none;
    object-fit: contain;
    object-position: right center;
    margin: 0;
}

.site-header .navbar {
    min-height: 130px;
    align-items: center;
}

.nav-links {
    margin-inline-start: 0;
    margin-inline-end: auto;
}

@media (max-width: 1024px) {
    .site-header .brand {
        width: 260px;
        min-width: 260px;
        max-width: 260px;
        height: 100px;
    }
    .site-header .navbar {
        min-height: 110px;
    }
}

@media (max-width: 768px) {
    .site-header .brand {
        width: 210px;
        min-width: 210px;
        max-width: 210px;
        height: 85px;
    }
    .site-header .navbar {
        min-height: 95px;
        padding-block: 5px;
    }
}

@media (max-width: 380px) {
    .site-header .brand {
        width: 180px;
        min-width: 180px;
        max-width: 180px;
        height: 70px;
    }
    .site-header .navbar {
        min-height: 80px;
    }
}

/* ==========================================================================
   HERO SLIDER — SEMAR (responsive height + image-filled side extensions)
   ========================================================================== */

.home-hero--slider {
    position: relative;
    display: block;
    inline-size: 100vw;
    max-inline-size: none;
    height: clamp(300px, 34vw, 500px);
    min-block-size: 0;
    margin-block: 0;
    margin-inline: calc(50% - 50vw);
    padding: 0;
    overflow: hidden;
    isolation: isolate;
    border-radius: 0;
    background: #173f2d;
}

.home-hero--slider .hero-slides {
    position: absolute;
    inset: 0;
    z-index: 0;
    overflow: hidden;
    background: #173f2d;
}

.home-hero--slider .hero-slide {
    position: absolute;
    inset: 0;
    overflow: hidden;
    opacity: 0;
    visibility: hidden;
    background: #173f2d;
    transition: opacity 1.2s ease-in-out, visibility 1.2s ease-in-out;
}

.home-hero--slider .hero-slide.active {
    z-index: 1;
    opacity: 1;
    visibility: visible;
}

/* Blurred duplicate fills the unused side space using the same slide image. */
.home-hero--slider .hero-slide img.hero-slide-bg {
    position: absolute;
    inset: -4%;
    z-index: 0;
    display: block;
    inline-size: 108% !important;
    block-size: 108% !important;
    max-inline-size: none !important;
    object-fit: cover;
    object-position: center center;
    filter: blur(22px) brightness(0.72);
    transform: scale(1.04);
}

/* Main artwork: keep its full composition visible, without cropping or distortion. */
.home-hero--slider .hero-slide img:not(.hero-slide-bg) {
    position: relative;
    z-index: 1;
    display: block;
    inline-size: 100% !important;
    block-size: 100% !important;
    max-inline-size: none !important;
    object-fit: contain;
    object-position: center center;
}

/* Artwork already contains its own title and CTA. */
.home-hero--slider .hero-overlay,
.home-hero--slider .home-hero-content {
    display: none !important;
}

/* Keep the two requested navigation actions below the banner. */
.home-hero-cta-row {
    display: flex;
    justify-content: center;
    align-items: center;
    flex-wrap: wrap;
    gap: 12px;
    inline-size: 100%;
    padding: 18px 16px 8px;
    margin: 0 auto;
}

.home-hero-cta-row .btn {
    min-inline-size: 132px;
    padding: 11px 24px;
    border: 1px solid var(--color-primary, #216b2b);
    border-radius: 999px;
    background: var(--color-primary, #216b2b);
    color: #fff;
    text-align: center;
    box-shadow: var(--shadow-sm);
}

.home-hero-cta-row .btn:hover {
    background: var(--color-primary-hover, #174f20);
    color: #fff;
    transform: translateY(-2px);
}

.home-hero-cta-row .btn.outline {
    background: transparent;
    color: var(--color-primary, #216b2b);
    border-color: var(--color-primary, #216b2b);
}

.home-hero-cta-row .btn.outline:hover {
    background: var(--color-primary, #216b2b);
    color: #fff;
}

.hero-nav {
    position: absolute;
    top: 50%;
    z-index: 4;
    display: inline-flex;
    align-items: center;
    justify-content: center;
    inline-size: 48px;
    block-size: 48px;
    padding: 0;
    border: 1px solid rgba(255, 255, 255, 0.55);
    border-radius: 50%;
    background: rgba(20, 45, 20, 0.48);
    color: #fff;
    font-size: 18px;
    line-height: 1;
    cursor: pointer;
    box-shadow: 0 4px 20px rgba(0, 0, 0, 0.2);
    backdrop-filter: blur(8px);
    -webkit-backdrop-filter: blur(8px);
    transform: translateY(-50%);
    transition: background var(--transition-fast), transform var(--transition-fast);
}

.hero-nav:hover {
    background: rgba(20, 45, 20, 0.72);
    transform: translateY(-50%) scale(1.08);
}

.hero-nav:active {
    transform: translateY(-50%) scale(0.98);
}

.hero-prev { inset-inline-start: 24px; }
.hero-next { inset-inline-end: 24px; }

.hero-dots {
    position: absolute;
    inset-inline-start: 50%;
    bottom: 14px;
    z-index: 4;
    display: flex;
    gap: 10px;
    transform: translateX(-50%);
}

.hero-dot {
    inline-size: 10px;
    block-size: 10px;
    padding: 0;
    border: 0;
    border-radius: 50%;
    background: rgba(255, 255, 255, 0.62);
    cursor: pointer;
    transition: inline-size 0.3s ease, background 0.3s ease, border-radius 0.3s ease;
}

.hero-dot.active {
    inline-size: 28px;
    border-radius: 5px;
    background: var(--color-accent, #f4a261);
}

@media (max-width: 768px) {
    .home-hero--slider {
        /* Preserve the current mobile appearance and source image ratio. */
        height: auto;
        aspect-ratio: 1774 / 887;
    }

    .home-hero--slider .hero-slide img.hero-slide-bg {
        filter: blur(16px) brightness(0.72);
    }

    .home-hero-cta-row {
        gap: 8px;
        padding: 12px 12px 6px;
    }

    .home-hero-cta-row .btn {
        min-inline-size: 0;
        padding: 9px 18px;
        font-size: var(--font-size-sm);
    }

    .hero-nav {
        inline-size: 36px;
        block-size: 36px;
        font-size: 13px;
    }

    .hero-prev { inset-inline-start: 8px; }
    .hero-next { inset-inline-end: 8px; }

    .hero-dots {
        bottom: 7px;
        gap: 7px;
    }

    .hero-dot {
        inline-size: 8px;
        block-size: 8px;
    }

    .hero-dot.active {
        inline-size: 22px;
    }
}

@media (max-width: 380px) {
    .hero-nav {
        inline-size: 32px;
        block-size: 32px;
        font-size: 12px;
    }

    .home-hero-cta-row .btn {
        padding-inline: 14px;
    }
}








{% extends "base.html" %}
{% load static %}
{% block title %}SEMAR — متجر الخضار والفاكهة الطازجة{% endblock %}

{# ===== HERO SLIDER (full-bleed, single image per slide) ===== #}
{% block hero %}
<section class="home-hero home-hero--slider" id="homeHero">
    <div class="hero-slides" aria-hidden="true">

        <!-- Slide 1: one image for desktop and mobile -->
        <div class="hero-slide active">
            <img class="hero-slide-bg" src="{% static 'img/hero.png' %}" alt="" aria-hidden="true">
            <img src="{% static 'img/hero.png' %}" alt="" fetchpriority="high">
        </div>

        <!-- Slide 2 -->
        <div class="hero-slide">
            <img class="hero-slide-bg" src="{% static 'img/hero-2-desktop.jpg' %}" alt="" aria-hidden="true">
            <img src="{% static 'img/hero-2-desktop.jpg' %}" alt="" loading="lazy">
        </div>

        <!-- Slide 3 -->
        <div class="hero-slide">
            <img class="hero-slide-bg" src="{% static 'img/hero-3-desktop.jpg' %}" alt="" aria-hidden="true">
            <img src="{% static 'img/hero-3-desktop.jpg' %}" alt="" loading="lazy">
        </div>

        <div class="hero-overlay"></div>
    </div>


    <button class="hero-nav hero-prev" type="button" aria-label="السابق">&#10094;</button>
    <button class="hero-nav hero-next" type="button" aria-label="التالي">&#10095;</button>

    <div class="hero-dots">
        <button class="hero-dot active" type="button" data-index="0" aria-label="شريحة 1"></button>
        <button class="hero-dot" type="button" data-index="1" aria-label="شريحة 2"></button>
        <button class="hero-dot" type="button" data-index="2" aria-label="شريحة 3"></button>
    </div>
</section>

<div class="home-hero-cta-row" aria-label="روابط المتجر">
    <a class="btn" href="{% url 'catalog:product_list' %}">تسوّق الآن</a>
    <a class="btn outline" href="{% url 'store_settings:public' %}">عن المتجر</a>
</div>
{% endblock %}
{# ===== /HERO SLIDER ===== #}

{% block content %}

    {% if categories %}
        <section class="section">
            <div class="section-head">
                <h2>تصفّح الأقسام</h2>
            </div>
            <div class="grid category-grid">
                {% for category_node in categories %}
                    <a class="category-card" href="{% url 'catalog:category_products' category_node.slug %}">
                        {% if category_node.image %}
                            <img class="category-thumb" src="{{ category_node.image.url }}" alt="{{ category_node.name }}" loading="lazy">
                        {% endif %}
                        <span class="cat-name">{{ category_node.name }}</span>
                    </a>
                {% endfor %}
            </div>
        </section>
    {% endif %}

    <section class="section">
        <div class="section-head">
            <h2>منتجات مميزة</h2>
            <a class="btn sm outline" href="{% url 'catalog:product_list' %}">كل المنتجات</a>
        </div>
        {% if featured_products %}
            <div class="grid products featured-grid">
                {% for product in featured_products %}
                    <article class="product-card">
                        <a class="thumb" href="{% url 'catalog:product_detail' slug=product.slug %}">
                            {% with image=product.images.first %}
                                {% if image %}
                                    <img src="{{ image.image.url }}" alt="{{ product.name }}" loading="lazy">
                                {% else %}
                                    <div class="media-placeholder"><span>SEMAR</span></div>
                                {% endif %}
                            {% endwith %}
                        </a>
                        <div class="body">
                            <span class="cat">{{ product.category.name }}</span>
                            <h3><a href="{% url 'catalog:product_detail' slug=product.slug %}">{{ product.name }}</a></h3>
                            {% with variant=product.available_variants.0 %}
                                {% if variant %}
                                    <span class="price">يبدأ من {{ variant.sale_price }} جنيه</span>
                                {% endif %}
                            {% endwith %}
                        </div>
                    </article>
                {% endfor %}
            </div>
        {% else %}
            <div class="card empty"><p>لا توجد منتجات مميزة حاليًا.</p></div>
        {% endif %}
    </section>

    <section class="section">
        <div class="trust-grid">
            <div class="trust-item">
                <h3>دفع نقدًا عند الاستلام</h3>
                <p>ادفع نقدًا عند استلام طلبك.</p>
            </div>
            <div class="trust-item">
                <h3>تأكيد الطلب</h3>
                <p>يتواصل معك موظف المحل لتأكيد الطلب.</p>
            </div>
            <div class="trust-item">
                <h3>منتجات طازجة</h3>
                <p>متجر متخصص في الخضار والفاكهة الطازجة.</p>
            </div>
        </div>
    </section>

    <section class="final-cta">
        <h2>جاهز لتسوّق الطازج؟</h2>
        <p>تصفّح المتجر واختر ما يناسبك.</p>
        <a class="btn" href="{% url 'catalog:product_list' %}">تصفّح المتجر</a>
    </section>

    <script>
    document.addEventListener('DOMContentLoaded', () => {
      const hero = document.getElementById('homeHero');
      if (!hero) return;

      const slides = hero.querySelectorAll('.hero-slide');
      const dots = hero.querySelectorAll('.hero-dot');
      const prevBtn = hero.querySelector('.hero-prev');
      const nextBtn = hero.querySelector('.hero-next');
      if (!slides.length) return;

      let current = 0;
      let timer = null;
      const INTERVAL = 4500;

      const show = (i) => {
        slides.forEach(s => s.classList.remove('active'));
        dots.forEach(d => d.classList.remove('active'));
        slides[i].classList.add('active');
        if (dots[i]) dots[i].classList.add('active');
        current = i;
      };

      const next = () => show((current + 1) % slides.length);
      const prev = () => show((current - 1 + slides.length) % slides.length);

      const startAuto = () => { stopAuto(); timer = setInterval(next, INTERVAL); };
      const stopAuto = () => { if (timer) { clearInterval(timer); timer = null; } };

      if (nextBtn) nextBtn.addEventListener('click', () => { next(); startAuto(); });
      if (prevBtn) prevBtn.addEventListener('click', () => { prev(); startAuto(); });

      dots.forEach((dot, i) => {
        dot.addEventListener('click', () => { show(i); startAuto(); });
      });

      hero.addEventListener('mouseenter', stopAuto);
      hero.addEventListener('mouseleave', startAuto);
      startAuto();
    });
    </script>

{% endblock %}
