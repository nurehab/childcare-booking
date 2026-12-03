// Live booking cost: rate × hours + extra children fee − first-booking discount (the server computes it again).
(function () {
    var form = document.getElementById('bookForm');
    if (!form) {
        return;
    }
    var rate = +form.dataset.rate, extra = +form.dataset.extra, discount = +form.dataset.discount;
    function money(n) { return Math.round(n).toLocaleString('en-US').replace(/,/g, '٬') + ' ج.م'; }
    function update() {
        var hours = +form.elements.hours.value || 1;
        var kids = form.querySelectorAll('input[name=children]:checked').length || 1;
        var base = rate * hours, more = extra * hours * (kids - 1), cut = Math.round((base + more) * discount / 100);
        document.getElementById('cHours').textContent = hours;
        document.getElementById('cBase').textContent = money(base);
        document.getElementById('cExtraRow').hidden = kids < 2;
        document.getElementById('cExtra').textContent = money(more);
        var d = document.getElementById('cDiscount');
        if (d) { d.textContent = '− ' + money(cut); }
        document.getElementById('cTotal').textContent = money(base + more - cut);
    }
    form.addEventListener('change', update);
    update();
})();
