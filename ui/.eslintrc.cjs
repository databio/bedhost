module.exports = {
  root: true,
  env: { browser: true, es2020: true },
  extends: ['eslint:recommended', 'plugin:@typescript-eslint/recommended', 'plugin:react-hooks/recommended'],
  // src/vendor/telltale is copied in by telltale's scripts/vendor.sh and never edited here
  ignorePatterns: ['dist', '.eslintrc.cjs', 'src/vendor/telltale'],
  parser: '@typescript-eslint/parser',
  plugins: ['react-refresh'],
  rules: {
    'react-refresh/only-export-components': ['warn', { allowConstantExport: true }],
  },
};
