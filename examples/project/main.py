from stats import total
from words import greet
items = [2, 5, 8]
other = items
other[-1] = 10
print(greet("世界"))
print(total(items))
