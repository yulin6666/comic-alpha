import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch,sentinel
import requests
import httpx
from openai import APITimeoutError, APIConnectionError
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'backend'))
import provider
from provider_errors import provider_error_response


class ProviderTransportTests(unittest.TestCase):
    def test_openai_sdk_and_adapter_do_not_repeat_ambiguous_paid_requests(self):
        request=httpx.Request('POST','https://api.openai.com/v1/images/edits')
        for error in [APITimeoutError(request=request),APIConnectionError(request=request)]:
            with self.subTest(error=type(error).__name__),patch.object(provider,'OpenAI') as client,patch.object(provider,'_collect_openai_reference_images',return_value=[]):
                client.return_value.images.generate.side_effect=error
                with self.assertRaises(type(error)):
                    provider.generate_openai_image_core('fixture',api_key='fixture',max_retries=3)
                self.assertEqual(client.call_args.kwargs['max_retries'],0)
                self.assertEqual(client.call_args.kwargs['timeout'],600)
                self.assertEqual(client.return_value.images.generate.call_count,1)
    def test_connection_establishment_retries_once_and_then_uses_the_same_request(self):
        body={'prompt':'fixture'}
        with patch.object(provider.requests,'post',side_effect=[requests.exceptions.ConnectTimeout('fixture'),sentinel.response]) as post,patch.object(provider.time,'sleep'):
            result=provider._post_codex_image('https://example.invalid/responses',{'Authorization':'fixture'},body)
        self.assertIs(result,sentinel.response);self.assertEqual(post.call_count,2)
        self.assertEqual(post.call_args_list[0],post.call_args_list[1])
    def test_ambiguous_network_failures_never_submit_a_duplicate_image_job(self):
        for error in [requests.exceptions.ReadTimeout('private-upstream-detail'),requests.exceptions.ConnectionError('private-upstream-detail')]:
            with self.subTest(error=type(error).__name__),patch.object(provider,'_resolve_codex_access_token',return_value='fixture'),patch.object(provider,'_collect_openai_reference_images',return_value=[]),patch.object(provider.requests,'post',side_effect=error) as post:
                with self.assertRaises(type(error)):provider.generate_codex_image_core('fixture',max_retries=3)
                self.assertEqual(post.call_count,1)
    def test_connect_retries_remain_bounded_even_when_provider_retry_limit_is_larger(self):
        with patch.object(provider,'_resolve_codex_access_token',return_value='fixture'),patch.object(provider,'_collect_openai_reference_images',return_value=[]),patch.object(provider.requests,'post',side_effect=requests.exceptions.ConnectTimeout('fixture')) as post,patch.object(provider.time,'sleep'):
            with self.assertRaises(requests.exceptions.ConnectTimeout):provider.generate_codex_image_core('fixture',max_retries=3)
            self.assertEqual(post.call_count,2)
    def test_timeout_messages_distinguish_connecting_from_model_response_without_details(self):
        connect=provider_error_response(requests.exceptions.ConnectTimeout('private-upstream-detail'))[0]
        read=provider_error_response(requests.exceptions.ReadTimeout('private-upstream-detail'))[0]
        self.assertEqual(connect['code'],'provider_connect_timeout');self.assertEqual(read['code'],'provider_timeout')
        self.assertNotIn('private-upstream-detail',connect['error']);self.assertNotIn('private-upstream-detail',read['error'])
    def test_background_service_inherits_system_proxy_and_preserves_user_choices(self):
        path=Path(__file__).resolve().parents[2]/'scripts/run.py'
        spec=importlib.util.spec_from_file_location('panelplay_run_test',path);runner=importlib.util.module_from_spec(spec);spec.loader.exec_module(runner)
        env={'HTTPS_PROXY':'http://user-choice.invalid:9000','NO_PROXY':'example.local'}
        with patch.object(runner,'getproxies',return_value={'http':'http://127.0.0.1:7897','https':'http://127.0.0.1:7897'}):result=runner.player_environment(env)
        self.assertEqual(result['HTTPS_PROXY'],env['HTTPS_PROXY']);self.assertEqual(result['HTTP_PROXY'],'http://127.0.0.1:7897')
        self.assertIn('localhost',result['NO_PROXY']);self.assertIn('127.0.0.1',result['NO_PROXY']);self.assertIn('example.local',result['NO_PROXY']);self.assertNotIn('HTTP_PROXY',env)

if __name__=='__main__':unittest.main()
