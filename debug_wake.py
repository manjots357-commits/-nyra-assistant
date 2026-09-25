# Debug script for wake service
from app.voice.wake_service import run_wake_loop_iteration
from app.voice.state import voice_state
from app.voice.wake_state import wake_word_state
from unittest.mock import MagicMock

# Reset states
voice_state._state = {'state': 'STANDBY'}
wake_word_state._state = {'detected': None, 'error': None, 'enabled': True, 'last_error': None}

print('=== Debug Test with Prints ===')

# Let's manually trace through what should happen
transcript = 'NYRA, you have a big problem'
print(f'Input transcript: {repr(transcript)}')

# Mock the provider
mock_provider = MagicMock()
mock_provider.listen_once = MagicMock(return_value=(True, transcript))
print('Provider mocked to return: (True, transcript)')

# Call the function and see what happens
print('\nCalling run_wake_loop_iteration...')
result = run_wake_loop_iteration(
    mock_provider,
    greeter=None,
    session=None
)
print(f'Function returned: {repr(result)}')
print(f'Type of result: {type(result)}')

# Check states after call
print(f'\nState after call: {voice_state.snapshot()}')
print(f'Wake word state after call: {wake_word_state.snapshot()}')
