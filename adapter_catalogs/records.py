"""Construct independent catalog records in the adapter API's schema."""


def type_entry(template, *, arity=(0,), attributes=(), imports=(), ownership='value',
               representation='value', requirements=()):
    return {
        'arity': list(arity),
        'attributes': list(attributes),
        'fidelity': 'conditional' if requirements else 'exact',
        'imports': list(imports),
        'notes': [],
        'ownership': ownership,
        'representation': representation,
        'requirements': list(requirements),
        'template': template,
    }


def operation(template, *, returns, parameters, symbols, requirements, imports=(),
              effect='pure', form='expression', notes=(), type_parameters=()):
    return {
        'effect': effect,
        'fidelity': 'conditional',
        'form': form,
        'imports': list(imports),
        'notes': list(notes),
        'parameters': list(parameters),
        'requirements': list(requirements),
        'returns': returns,
        'symbols': list(symbols),
        'template': template,
        'type_parameters': list(type_parameters),
    }


def module(description, directive='', *, link=None, namespace=None):
    return {'description': description, 'directive': directive, 'link': link, 'namespace': namespace}
