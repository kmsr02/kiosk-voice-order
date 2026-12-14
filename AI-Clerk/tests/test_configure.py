import importlib.util
from pathlib import Path
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('configure_local', Path(__file__).parents[1] / 'scripts' / 'configure-local.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class ConfigurationTests(unittest.TestCase):
    def test_claude_replaces_old_credentials_and_keeps_kiosk_settings(self):
        old = '-'.join(['sk', 'proj', 'a' * 48])
        new = '-'.join(['sk', 'ant', 'api03', 'b' * 48])
        with tempfile.TemporaryDirectory(prefix='ai-clerk-config-test-') as directory:
            root = Path(directory)
            target = root / '.env'
            target.write_text('AI_PROVIDER=openai\nOPENAI_API_KEY=' + old + '\nANTHROPIC_API_KEY=outdated\nPORT=9000\nKIOSK_TOKENS_JSON={"demo":"keep-this-token"}\n', encoding='utf-8')
            module.configure(root, lambda prompt: new)
            result = target.read_text(encoding='utf-8')
            self.assertNotIn(old, result)
            self.assertNotIn('OPENAI_API_KEY=', result)
            self.assertEqual(result.count('ANTHROPIC_API_KEY='), 1)
            self.assertIn('ANTHROPIC_API_KEY=' + new, result)
            self.assertIn('AI_PROVIDER=anthropic', result)
            self.assertIn('PORT=9000', result)
            self.assertIn('keep-this-token', result)
            self.assertEqual(list(root.glob('.env.*.tmp')), [])

    def test_invalid_or_openai_key_cannot_overwrite_existing_settings(self):
        with tempfile.TemporaryDirectory(prefix='ai-clerk-config-test-') as directory:
            root = Path(directory)
            target = root / '.env'
            original = 'AI_PROVIDER=anthropic\nANTHROPIC_API_KEY=existing\n'
            target.write_text(original, encoding='utf-8')
            for value in ['', 'wrong', '-'.join(['sk', 'proj', 'c' * 48])]:
                with self.assertRaises(RuntimeError):
                    module.configure(root, lambda prompt: value)
                self.assertEqual(target.read_text(encoding='utf-8'), original)
