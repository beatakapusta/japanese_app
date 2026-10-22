// Tailwind budowany raz do static/css/tailwind.css (npm run build:css) zamiast
// skryptu z cdn.tailwindcss.com, który generował CSS w przeglądarce przy każdej stronie.
// Po dodaniu nowych klas w szablonach/JS/Pythonie trzeba przebudować CSS.
/** @type {import('tailwindcss').Config} */
module.exports = {
  content: [
    './japanese_app/web/templates/**/*.html',
    './japanese_app/web/static/js/**/*.js',
    './japanese_app/**/*.py',
  ],
  theme: {
    extend: {
      colors: {
        // odcienie jak pink w Tailwindzie; 200/300/700 były używane w szablonach, a brakowało ich w palecie
        sakura: { 50: '#fdf2f8', 100: '#fce7f3', 200: '#fbcfe8', 300: '#f9a8d4', 500: '#ec4899', 600: '#db2777', 700: '#be185d' },
        ink: { 900: '#0f172a', 800: '#1e293b', 700: '#334155' },
      },
      fontFamily: {
        jp: ['"Noto Sans JP"', '"Yu Gothic"', '"Hiragino Sans"', 'sans-serif'],
      },
    },
  },
  plugins: [],
};
