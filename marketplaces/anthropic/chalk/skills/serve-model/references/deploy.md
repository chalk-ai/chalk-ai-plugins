# Authenticated vLLM deployment

[Chalk model serving](https://docs.chalk.ai/docs/compute/model-inference)
uses a scaling group for persistent traffic. This example keeps one GPU
allocated even while idle. Replace placeholders, verify capacity and confirm
the SDK environment and cost before running it. Use a reviewed image digest
and a compatible model commit.

```python
import chalkcompute as cc

if __name__ == "__main__":
    group = cc.ScalingGroup(
        name="<unique-group-name>",
        image="<approved-vllm-image-with-digest>",
        gpu="nvidia-l4:1",
        cpu="4",
        memory="16Gi",
        min_replicas=1,
        max_replicas=1,
        authenticated=True,
        port=8000,
        entrypoint=[
            "vllm", "serve", "<model-id>", "--revision", "<model-commit>",
            "--port", "8000", "--max-model-len", "4096",
        ],
        readiness_probe=cc.ReadinessProbe.http("/health"),
    )
    group.deploy(ready_timeout=1800.0)
    print(group.web_url)
```

After deployment, check the selected revision, replica health and the version
actually responding before routing traffic. If the wait times out, inspect
the existing rollout first. The timeout does not stop the group.
