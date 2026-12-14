// SPDX-FileCopyrightText: 2026 Alexander Waldemar Ahjolinna
// SPDX-License-Identifier: GPL-3.0-or-later

document.documentElement.classList.add('js');

// Sections fade in as they come into view.
const reveal = 'IntersectionObserver' in window
    ? new IntersectionObserver(entries => {
        for (const entry of entries) {
            if (entry.isIntersecting) {
                entry.target.classList.add('in');
                reveal.unobserve(entry.target);
            }
        }
    }, { rootMargin: '0px 0px -8% 0px' })
    : null;
document.querySelectorAll('.reveal, .showcase').forEach(el => reveal ? reveal.observe(el) : el.classList.add('in'));

// Screenshots open larger.
const box = document.querySelector('dialog.lightbox');
if (box && typeof box.showModal === 'function') {
    const img = box.querySelector('img');
    const caption = box.querySelector('figcaption');
    document.querySelectorAll('a.shot').forEach(link => link.addEventListener('click', event => {
        event.preventDefault();
        const thumb = link.querySelector('img');
        img.src = link.href;
        img.alt = thumb.alt;
        caption.textContent = link.dataset.caption || thumb.alt;
        box.classList.toggle('tall', link.classList.contains('tall'));
        box.showModal();
        box.querySelector('figure').scrollTop = 0;
    }));
    box.addEventListener('click', event => {
        if (event.target === box || event.target.closest('.close'))
            box.close();
    });
}

// The bar at the top gets a backdrop once the page moves.
const nav = document.querySelector('.nav');
const onScroll = () => nav.classList.toggle('scrolled', window.scrollY > 12);
window.addEventListener('scroll', onScroll, { passive: true });
onScroll();
