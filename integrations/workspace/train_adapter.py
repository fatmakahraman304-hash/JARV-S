"""Optional local LoRA fine-tuning, launched by FRIDAY's queue."""
import json
import sys
from pathlib import Path


def train(config):
    try:
        import torch
        from torch.utils.data import Dataset
        from transformers import AutoModelForCausalLM, AutoTokenizer, Trainer, TrainingArguments, DataCollatorForLanguageModeling
        from peft import LoraConfig, get_peft_model, TaskType
    except ImportError:
        raise SystemExit('Eğitim için pip install -r requirements-training.txt çalıştır')
    tokenizer = AutoTokenizer.from_pretrained(config['base_model'])
    if tokenizer.pad_token is None:
        tokenizer.pad_token = tokenizer.eos_token
    examples = []
    for line in Path(config['dataset']).read_text(encoding='utf-8').splitlines():
        row = json.loads(line)
        messages = row['messages']
        if not messages or not any(item['role'] == 'assistant' for item in messages):
            raise ValueError('Her örnek bir assistant yanıtı içermeli')
        text = tokenizer.apply_chat_template(messages, tokenize=False) if tokenizer.chat_template else '\n'.join(item['role'] + ': ' + item['content'] for item in messages) + tokenizer.eos_token
        examples.append(tokenizer(text, max_length=1024, truncation=True, add_special_tokens=False))
    class Samples(Dataset):
        def __len__(self):
            return len(examples)
        def __getitem__(self, index):
            return examples[index]
    model = AutoModelForCausalLM.from_pretrained(config['base_model'], torch_dtype=torch.float16 if torch.cuda.is_available() else torch.float32)
    model = get_peft_model(model, LoraConfig(task_type=TaskType.CAUSAL_LM, r=8, lora_alpha=16, lora_dropout=.05, target_modules='all-linear'))
    arguments = TrainingArguments(output_dir=config['output'], num_train_epochs=config['epochs'], per_device_train_batch_size=1, gradient_accumulation_steps=4, logging_steps=1, save_strategy='no', report_to=[], fp16=torch.cuda.is_available(), use_cpu=not torch.cuda.is_available())
    trainer = Trainer(model=model, args=arguments, train_dataset=Samples(), data_collator=DataCollatorForLanguageModeling(tokenizer=tokenizer, mlm=False))
    trainer.train()
    model.save_pretrained(config['output'])
    tokenizer.save_pretrained(config['output'])
    print('LoRA adaptörü kaydedildi. Kullanım için aynı taban model üzerinde PEFT ile yükleyin.', flush=True)


if __name__ == '__main__':
    train(json.loads(Path(sys.argv[1]).read_text(encoding='utf-8')))
