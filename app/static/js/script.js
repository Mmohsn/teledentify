// HEADER SCROLL EFFECT
const header = document.querySelector('header');
window.addEventListener('scroll', () => {
    header.classList.toggle('scrolled', window.scrollY > 20);
});

// MOBILE MENU TOGGLE
const hamburger = document.getElementById('hamburger');
const navMenu = document.getElementById('navMenu');

hamburger.addEventListener('click', () => {
    hamburger.classList.toggle('active');
    navMenu.classList.toggle('active');
});

// MOBILE DROPDOWN TOGGLE (hover doesn't fire on touch devices)
document.querySelectorAll('.dropdown > a').forEach(dropbtn => {
    dropbtn.addEventListener('click', function (e) {
        if (window.innerWidth <= 968) {
            e.preventDefault();
            this.closest('.dropdown').classList.toggle('active');
        }
    });
});

// CLOSE MENU WHEN A NON-DROPDOWN LINK IS CLICKED
document.querySelectorAll('nav a:not(.dropbtn)').forEach(link => {
    link.addEventListener('click', () => {
        hamburger.classList.remove('active');
        navMenu.classList.remove('active');
        document.querySelectorAll('.dropdown').forEach(d => d.classList.remove('active'));
    });
});

// SMOOTH SCROLLING — only for same-page anchors that actually exist in the DOM
document.querySelectorAll('a[href^="#"]').forEach(anchor => {
    anchor.addEventListener('click', function (e) {
        const href = this.getAttribute('href');
        if (href === '#') {
            e.preventDefault();
            window.scrollTo({ top: 0, behavior: 'smooth' });
            return;
        }
        const target = document.querySelector(href);
        if (target) {
            e.preventDefault();
            target.scrollIntoView({ behavior: 'smooth', block: 'start' });
        }
    });
});
