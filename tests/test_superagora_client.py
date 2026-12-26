import unittest
from unittest.mock import patch
from modules_src.superagora.superagora_mod import client

CFG = {'convex_url': 'https://example.invalid'}


class ClientTests(unittest.TestCase):
    @patch.object(client, 'http_json')
    def test_server_error_envelope_is_not_success(self, request):
        request.return_value = (200, {'status': 'error', 'errorMessage': 'private details'})
        with self.assertRaises(client.AgoraError) as error:
            client.history(CFG, 'test-token')
        self.assertNotIn('private details', str(error.exception))
        request.assert_called_once()

    @patch.object(client, 'http_json')
    def test_history_preserves_multiline_and_own_marker(self, request):
        message = dict(id='1', nickname='Ági', body='első\nmásodik', sentAt='2026-11-05T09:00:00Z', mine=False)
        request.return_value = (200, {'status': 'success', 'value': [message]})
        self.assertEqual(client.history(CFG, 'test-token'), [message])

    @patch.object(client, 'http_json')
    def test_ambiguous_duplicate_history_is_rejected(self, request):
        message = dict(id='1', nickname='Ági', body='szia', sentAt='now', mine=True)
        request.return_value = (200, {'status': 'success', 'value': [message, message]})
        with self.assertRaises(client.AgoraError):
            client.history(CFG, 'test-token')

    @patch.object(client, 'http_json')
    def test_empty_send_never_reaches_server(self, request):
        with self.assertRaises(client.AgoraError):
            client.send(CFG, 'test-token', ' \n ')
        request.assert_not_called()

    @patch.object(client, 'http_json')
    def test_send_is_single_mutation_and_returns_null(self, request):
        request.return_value = (200, {'status': 'success', 'value': None})
        self.assertIsNone(client.send(CFG, 'test-token', 'Szia'))
        request.assert_called_once()
        self.assertTrue(request.call_args.args[0].endswith('/api/mutation'))
