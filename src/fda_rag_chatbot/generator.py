"""
Generator module for chatbot

Generates responses using OpenAI GPT-4.1-mini with full-text context stuffing.
"""
import yaml
import os
from typing import List, Dict
from openai import OpenAI


def load_prompt_template() -> Dict:
    """Load full-text QA prompt template from YAML, falling back to defaults."""
    try:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        prompt_path = os.path.join(base_dir, 'prompts/single_letter_full_text_qa.yaml')
        with open(prompt_path, 'r') as f:
            prompts = yaml.safe_load(f)
        return prompts.get('prompts', {})
    except Exception as e:
        print(f"⚠ Warning: Could not load prompt template: {e}")
        return get_default_prompts()


def get_default_prompts() -> Dict:
    """Fallback prompt template."""
    return {
        'system_prompt': 'You are an FDA regulatory expert assistant with access to the complete text of an FDA warning letter.',
        'user_prompt_template': 'Below is the complete text of an FDA warning letter. Please answer the question based on this letter.\n\nFULL WARNING LETTER TEXT:\n{full_letter_text}\n\nQUESTION: {question}'
    }


def generate_full_context_response(
    question: str,
    full_letter_text: str,
    conversation_history: List[Dict],
    model_id: str = "gpt-4.1-mini"
) -> Dict:
    """
    Generate response using full letter text (context stuffing, no RAG retrieval).

    Args:
        question: User question
        full_letter_text: Complete warning letter text
        conversation_history: Previous conversation turns
        model_id: OpenAI model ID

    Returns:
        Dict with keys: answer, sources (always empty list)
    """
    try:
        client = OpenAI(api_key=os.environ['OPENAI_API_KEY'])

        prompts = load_prompt_template()
        system_prompt = prompts.get('system_prompt', '')
        user_prompt_template = prompts.get('user_prompt_template', '')

        user_prompt = user_prompt_template.format(
            full_letter_text=full_letter_text,
            question=question
        )

        messages = [{'role': 'system', 'content': system_prompt}]

        for turn in conversation_history:
            messages.append({'role': 'user', 'content': turn.get('question', '')})
            messages.append({'role': 'assistant', 'content': turn.get('answer', '')})

        messages.append({'role': 'user', 'content': user_prompt})

        print(f"Calling OpenAI (full-context) with model: {model_id}")
        response = client.chat.completions.create(
            model=model_id,
            messages=messages,
            max_tokens=768,
            temperature=0.3
        )

        answer = response.choices[0].message.content

        return {
            'answer': answer,
            'sources': []
        }

    except Exception as e:
        print(f"✗ Error generating full-context response: {e}")
        import traceback
        traceback.print_exc()

        return {
            'answer': f'I encountered an error generating a response: {str(e)}',
            'sources': []
        }
