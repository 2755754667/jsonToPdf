from typing import Any


EXPERIMENT_OPTIONS_KEY = "__experiment_options"


def attach_experiment_options(data: dict[str, Any], options: dict[str, Any] | None) -> dict[str, Any]:
    """把压测实验参数附加到任务输入数据的保留字段中。"""
    stored_data = dict(data)
    if options is not None:
        stored_data[EXPERIMENT_OPTIONS_KEY] = options
    return stored_data


def split_experiment_options(data: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    """从任务输入数据中剥离压测实验参数，避免模板渲染直接使用内部字段。"""
    template_data = dict(data)
    options = template_data.pop(EXPERIMENT_OPTIONS_KEY, {})
    if not isinstance(options, dict):
        return template_data, {}
    return template_data, options
