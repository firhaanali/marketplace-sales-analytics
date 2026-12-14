import js from '@eslint/js'
import { defineConfig } from 'eslint/config'
import tseslint from 'typescript-eslint'
import react from 'eslint-plugin-react'
import reactHooks from 'eslint-plugin-react-hooks'
import globals from 'globals'

// ESLint 9 flat config (was .eslintrc.cjs). ESLint stays on 9 until eslint-plugin-react supports 10.
export default defineConfig(
  { ignores: ['dist', 'public', 'tests', '*.config.{js,ts}'] },
  {
    files: ['src/**/*.{ts,tsx}'],
    extends: [js.configs.recommended, tseslint.configs.recommended, react.configs.flat.recommended],
    plugins: { 'react-hooks': reactHooks },
    languageOptions: {
      ecmaVersion: 2020,
      sourceType: 'module',
      globals: globals.browser,
      parserOptions: { ecmaFeatures: { jsx: true } },
    },
    settings: { react: { version: 'detect' } },
    rules: {
      // the two classic hook rules; react-hooks 7's compiler rules are left out on purpose
      'react-hooks/rules-of-hooks': 'error',
      'react-hooks/exhaustive-deps': 'warn',
      'react/prop-types': 'off',
      // empty catch on purpose around localStorage/sessionStorage (they throw in private mode)
      'no-empty': ['error', { allowEmptyCatch: true }],
      // apostrophes in JSX text are safe in React; forcing &apos; only adds noise
      'react/no-unescaped-entities': 'off',
      'react/react-in-jsx-scope': 'off',
      '@typescript-eslint/no-unused-vars': ['error'],
      // `set.has(k) ? set.delete(k) : set.add(k)` and `!x && f()` are deliberate idioms here
      '@typescript-eslint/no-unused-expressions': ['error', { allowShortCircuit: true, allowTernary: true }],
      'no-unused-vars': 'off',
      '@typescript-eslint/no-explicit-any': 'warn',
    },
  },
)
