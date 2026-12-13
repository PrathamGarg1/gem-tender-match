import eslint from '@eslint/js';
import cdkPlugin from 'eslint-plugin-awscdk';
import { defineConfig } from 'eslint/config';
import tseslint from 'typescript-eslint';

export default defineConfig([
  { ignores: ['cdk.out/**', 'node_modules/**', 'instance/**'] },
  {
    files: ['lib/**/*.ts', 'bin/*.ts'],
    extends: [
      eslint.configs.recommended,
      ...tseslint.configs.recommended,
      cdkPlugin.configs.recommended,
    ],
  },
  {
    files: ['test/**/*.ts', '*.config.ts'],
    extends: [eslint.configs.recommended, ...tseslint.configs.recommended],
  },
]);
