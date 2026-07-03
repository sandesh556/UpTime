module.exports = {
  root: true,
  env: {
    browser: true,
    es2022: true,
    node: true,
  },
  extends: ['eslint:recommended', 'plugin:vue/vue3-recommended'],
  parserOptions: {
    ecmaVersion: 2022,
    sourceType: 'module',
  },
  rules: {
    // The templates are hand-formatted and readable; don't force re-wrapping
    // every multi-attribute element onto one-attribute-per-line (purely stylistic).
    'vue/max-attributes-per-line': 'off',
    // Short elements like <h1 class="title">UpTime</h1> read better on one line.
    'vue/singleline-html-element-content-newline': 'off',
    // Codebase self-closes void elements (<input />), the HTML5/JSX-style norm.
    'vue/html-self-closing': ['warn', { html: { void: 'always' } }],
  },
}
