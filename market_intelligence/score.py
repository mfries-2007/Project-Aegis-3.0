class Score:

    def __init__(self):

        self.value = 0

    def add(self, points):

        self.value += points

    def total(self):

        return self.value